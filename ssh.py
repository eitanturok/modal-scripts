# Run `modal run ssh.py --gpu L4 --image vllm`
# modified from https://gist.github.com/Idhant297/e1affeb54c3e29d10e3f07c8094705d8
import modal, subprocess, time, argparse, importlib, sys, pathlib
from pathlib import Path
from images import IMAGES

MINUTES = 60
HOURS = 60

# Expand the pubkey path on YOUR machine (client side). No existence check here.
pubkey_path = str(Path("~/.ssh/id_ed25519.pub").expanduser())

ssh_image = (
    modal.Image.debian_slim()
    .apt_install("openssh-server")
    .run_commands(
        "mkdir -p /run/sshd /root/.ssh",
        "chmod 700 /root/.ssh",
        'echo "PasswordAuthentication no" >> /etc/ssh/sshd_config',
        'echo "PermitRootLogin prohibit-password" >> /etc/ssh/sshd_config',
    )
    .add_local_file(pubkey_path, "/root/.ssh/authorized_keys", copy=True)
    .run_commands("chmod 600 /root/.ssh/authorized_keys")
)

app = modal.App("ssh-into-modal-gpu")

@app.cls(image=ssh_image)
class SSHBox:
    @modal.method()
    def run(self):
        # Start sshd in the background (logs to stderr with -e)
        subprocess.Popen(["/usr/sbin/sshd", "-D", "-e"])
        # Expose port 22 via Modal tunnel (SSH is already encrypted)
        with modal.forward(port=22, unencrypted=True) as t:
            host, port = t.tcp_socket
            print(f"SSH ready. Connect with:\n  ssh -p {port} root@{host}")
            # Best-effort visibility into mounts
            try:
                subprocess.run(["bash", "-lc", "ls -lah /vol || true"], check=False)
            except Exception:
                pass
            while True:
                time.sleep(60)

@app.local_entrypoint()
def main(
    cpu: int = 0,                   # optional; vCPU cores
    memory: int = 0,                # optional; GB
    gpu: str = "",                  # optional; e.g., "H100", "H100:3", "A100-80GB"
    timeout: int = 24,               # optional; hours
    image: str = "",                # optional; e.g., "ubuntu:22.04" or path to function that returns image
    add_python: str = "",           # optional; python version when using debian_slim
    mount=None,                     # optional; repeatable local mounts: local[:/remote]
    volume=None,                    # optional; repeatable volume names
    detach: bool = False,           # optional; accepted for parity (handled by CLI)
):
    """
    Launch an SSH-enabled container with configurable GPU and volume options.
    Args:
        gpu: GPU configuration (e.g., "A100-40GB", "H100:2", "L40S", "any")
        volume: Volume names to mount (can be specified multiple times)
    Examples:
        modal run ssh.py --gpu H100
        modal run ssh.py --gpu "A100-80GB:2"
        modal run ssh.py --volume my-data --volume my-models
        modal run ssh.py --gpu L40S --volume my-volume
    """

    # check if `image` in our locally predefined `IMAGES`
    default_image = modal.Image.from_registry("nvidia/cuda:12.8.0-devel-ubuntu22.04", add_python="3.12")
    image = IMAGES.get(image, default_image)

    runtime_image = (
        image
        .apt_install("openssh-server")
        .run_commands(
            "mkdir -p /run/sshd /root/.ssh",
            "chmod 700 /root/.ssh",
            'echo "PasswordAuthentication no" >> /etc/ssh/sshd_config',
            'echo "PermitRootLogin prohibit-password" >> /etc/ssh/sshd_config',
        )
        .add_local_file(pubkey_path, "/root/.ssh/authorized_keys", copy=True)
        .run_commands("chmod 600 /root/.ssh/authorized_keys")
    )

    # If using a registry image and add_python provided, best-effort install python
    if image and add_python:
        try:
            runtime_image = runtime_image.apt_install(
                f"python{add_python}", "python3-pip"
            )
        except Exception:
            pass

    # Process mount arguments (local directory mounts)
    mounts_list = []
    if mount:
        mount_list = [mount] if isinstance(mount, str) else mount
        for spec in mount_list:
            if not spec:
                continue
            if ":" in spec:
                local, remote = spec.split(":", 1)
                remote_path = remote
            else:
                local = spec
                remote_path = f"/mounts/{Path(local).expanduser().name}"
            mounts_list.append(
                modal.Mount.from_local_dir(
                    str(Path(local).expanduser()), remote_path=remote_path
                )
            )

    # Process volume arguments - handle both string and list cases
    volume_config = {}
    if volume:
        # If volume is a string (single volume), convert to list
        if isinstance(volume, str):
            volume_list = [volume]
        else:
            volume_list = volume

        for vol_name in volume_list:
            if vol_name:  # Skip empty strings
                # Create or get existing volume
                vol = modal.Volume.from_name(vol_name, create_if_missing=True)
                # Mount at /vol/<volume_name>
                mount_path = f"/vol/{vol_name}"
                volume_config[mount_path] = vol
                print(f"Volume '{vol_name}' will be mounted at {mount_path}")

    print(f"Starting SSH container with GPU: {gpu or 'none'}")
    if volume_config:
        print(f"Mounting {len(volume_config)} volume(s)")

    # Launch via Sandbox to apply dynamic image/cpu/memory/gpu/volumes/mounts
    sb_kwargs = {
        "app": app,
        "image": runtime_image,
        "unencrypted_ports": [22],
    }
    if timeout and timeout > 0:
        # Convert hours -> seconds for Sandbox
        sb_kwargs["timeout"] = timeout * MINUTES * HOURS
    if gpu:
        sb_kwargs["gpu"] = gpu
    if volume_config:
        sb_kwargs["volumes"] = volume_config
    if cpu and cpu > 0:
        sb_kwargs["cpu"] = float(cpu)
    if memory and memory > 0:
        # Convert GB -> MiB for Sandbox
        sb_kwargs["memory"] = int(memory) * 1024
    if mounts_list:
        sb_kwargs["mounts"] = mounts_list

    sb = modal.Sandbox.create(**sb_kwargs)
    # Start sshd
    sb.exec("/usr/sbin/sshd", "-D", "-e")
    tunnel = sb.tunnels()[22]
    host, port = tunnel.tcp_socket
    print(f"SSH ready. Connect with:\n  ssh -p {port} root@{host}")
    try:
        subprocess.run(["bash", "-lc", "ls -lah /vol || true"], check=False)
    except Exception:
        pass

    # Keep alive until interrupted; --detach is handled by CLI
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        sb.terminate()
