import modal


CUDA_VERSION = "12.8.0"  # should be no greater than host CUDA version
CUDA_FLAVOR = "devel"  #  includes full CUDA toolkit
OPERATING_SYS = "ubuntu22.04"
CUDA_TAG = f"{CUDA_VERSION}-{CUDA_FLAVOR}-{OPERATING_SYS}"

#***** sglang *****

setup_env_and_wd = '. $HOME/.local/bin/env && cd ../home'

SGL_REPO = "eitanturok/sglang"
SGL_BRANCH = "flexible-vocab-frspec"

sglang_image = (
        modal.Image.from_registry(f"nvidia/cuda:{CUDA_TAG}", add_python="3.11")
        .entrypoint([])  # removes chatty prints on entry
        .apt_install(
            "git",
            "curl",
            "libnuma-dev", # Add NUMA library for sgl_kernel
            # "numactl", # https://github.com/sgl-project/sglang/issues/7868
        )
        # each command is in a fresh shell which means
        # 1) the working directory is reset to `/root`
        # 2) all environment variables are reset
        # So every time we run a new command we have to change directories and setup the environment variables
        # Note: cannot run files with `source` (e.g.`source .venv/bin/activate`). Must use `.` instead (e.g.`. .venv/bin/activate`)
        # `source` comes from `bash` but we only have `sh` installed
        .run_commands(
            "curl -LsSf https://astral.sh/uv/install.sh | sh",  # install uv
            f"{setup_env_and_wd} && uv --version",  # test uv
            f"{setup_env_and_wd} && git clone https://github.com/{SGL_REPO}.git && cd sglang && git switch {SGL_BRANCH}",  # clone sglang and switch to proper branch
            f'{setup_env_and_wd} && uv venv .venv && . .venv/bin/activate && cd sglang && uv pip install -e "python[all]"',  # setup venv and install sglang
        )
    )

#***** vllm *****

VLLM_REPO = "eitanturok/vllm"
VLLM_BRANCH = "fr-spec"

vllm_image = (
        modal.Image.from_registry(f"nvidia/cuda:{CUDA_TAG}", add_python="3.12")
        .entrypoint([])  # removes chatty prints on entry
        .apt_install(
            "git",
            "curl",
            "libnuma-dev", # Add NUMA library for sgl_kernel
        )
        # each command is in a fresh shell which means
        # 1) the working directory is reset to `/root`
        # 2) the environment is reset so all environment variables, .env files, .rc files are reset
        # Note: cannot run files with `source` here (e.g.` `source .venv/bin/activate`).
        # `source` comes from `bash` but we only have `sh` installed here
        .run_commands(
            # install uv
            "curl -LsSf https://astral.sh/uv/install.sh | sh",
            # test that uv works
            f"{setup_env_and_wd} && uv --version",
            # clone vllm, switch to proper branch, and pull latest changes
            f"{setup_env_and_wd} && git clone https://github.com/{VLLM_REPO}.git && cd vllm && git switch {VLLM_BRANCH} && git pull",
            # setup venv and install vllm
            # from https://docs.vllm.ai/en/stable/getting_started/installation/gpu.html#full-build-with-compilation
            f'{setup_env_and_wd} && uv venv .venv && . .venv/bin/activate && cd vllm && VLLM_USE_PRECOMPILED=1 uv pip install --editable ".[bench]"',
            # install hf_transfer for faster model downloads
            f'{setup_env_and_wd} && . .venv/bin/activate && uv pip install hf_transfer',
        )
        .env({
            "HF_HUB_ENABLE_HF_TRANSFER": "1", # faster model transfers
            "VLLM_USE_V1": "1", # use V1 Engine for faster inference https://blog.vllm.ai/2025/01/27/v1-alpha-release.html
            },
        )
    )

IMAGES = {'sglang': sglang_image, 'vllm': vllm_image}
