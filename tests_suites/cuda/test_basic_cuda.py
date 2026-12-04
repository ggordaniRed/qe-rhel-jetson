"""CUDA tests for Jetson RPMs using compatible CUDA and L4T containers."""
import pytest
import os
import shlex
from pathlib import Path
from logging import getLogger
logger = getLogger(__name__)
from tests_resources.container_ops import (
    build_container_image, run_container, cleanup_container_image,
    get_l4t_jetpack_image,
)

FILE = Path(os.path.realpath(__file__)).parent

# Pinned to the arm64 CUDA 13.2 image supplied for RHEL 10 / JetPack 7.2.1.
CUDA_13_2_UBI10_IMAGE = (
    "docker.io/nvidia/cuda:13.2.0-devel-ubi10"
    "@sha256:0d121ab89568209d31515c8c6482b0765ca437fbac4b1c239874798928a99f7b"
)
# Target sample categories to build (space-separated)
# Default: 1_Utilities + 0_Introduction (core validation, fast to build)
# Extended: CUDA_SAMPLES_TARGETS="1_Utilities 0_Introduction 3_CUDA_Features 6_Performance"
CUDA_SAMPLES_TARGETS = os.getenv("CUDA_SAMPLES_TARGETS", "1_Utilities 0_Introduction")
CUDA_ARCHITECTURES = os.getenv("CUDA_ARCHITECTURES", "87")


def _cuda_test_base_image():
    """Use a matching L4T image when available; otherwise use CUDA UBI 10."""
    return os.getenv("CUDA_TEST_BASE_IMAGE") or os.getenv("CUDA_DEVEL_IMAGE") or get_l4t_jetpack_image() or CUDA_13_2_UBI10_IMAGE


def _cuda_samples_version(base_image):
    """Pick CUDA Samples matching the image toolkit unless explicitly overridden."""
    override = os.getenv("CUDA_SAMPLES_VERSION")
    if override:
        return override
    return "v12.5" if "l4t-jetpack" in base_image else "v13.2"

class TestCUDA:
    """Test CUDA functionality on Jetson devices."""

    @pytest.fixture(scope="class")
    def l4t_cuda_image(self, ssh, hardware_info_session):
        """Build the CUDA samples image once per class, clean up after."""
        base_image = _cuda_test_base_image()
        samples_version = _cuda_samples_version(base_image)
        has_cudnn_samples = "l4t-jetpack" in base_image
        image_name = base_image.split("@", 1)[0].rsplit("/", 1)[-1].replace(":", "-")
        tag = f"cuda-tests:{image_name}-{samples_version}"
        logger.info("Building CUDA tests from base image %s", base_image)
        build_container_image(
            ssh, FILE / "Dockerfile.l4t_cuda_samples", tag,
            build_args={
                "CUDA_BASE_IMAGE": base_image,
                "CUDA_SAMPLES_VERSION": samples_version,
                "CUDA_SAMPLES_TARGETS": CUDA_SAMPLES_TARGETS,
                "CUDA_ARCHITECTURES": CUDA_ARCHITECTURES,
            },
            timeout=3600 if not has_cudnn_samples else 1800,
            suite_name="cuda",
        )
        yield {"tag": tag, "has_cudnn_samples": has_cudnn_samples}
        # Teardown
        cleanup_container_image(ssh, tag)

    @pytest.mark.critical
    def test_cuda_pytorch_container(self, ssh):
        """Test CUDA with PyTorch in a container (multiply tensors on GPU)."""
        tag = "cuda-pytorch-qe-tests"
        build_container_image(ssh, FILE / "Dockerfile.pytorch", tag, suite_name="cuda-pytorch")
        result = run_container(ssh, tag,
            "python3 -c 'import torch; print(torch.rand(10).cuda() * torch.rand(10).cuda())'")
        cleanup_container_image(ssh, tag)
        assert result.exit_status == 0, f"CUDA PyTorch test failed: {result.stderr}"

    @pytest.mark.critical
    def test_l4t_device_query(self, ssh, l4t_cuda_image):
        """Test CUDA deviceQuery — enumerates GPU properties."""
        result = run_container(ssh, l4t_cuda_image["tag"],
            "bash -c 'cd /cuda-samples/Samples/1_Utilities/deviceQuery && ./deviceQuery'")
        assert result.exit_status == 0, f"deviceQuery failed: {result.stderr}"
        assert "Result = PASS" in result.stdout, f"deviceQuery did not pass: {result.stdout}"

    def test_l4t_cuda_samples(self, ssh, l4t_cuda_image):
        """Run all non-graphical CUDA samples that were built in the container.
        Discovers executables from /cuda-samples/Samples/ source tree.
        Runs each sample from its own directory so sdkFindFilePath finds data files."""
        # Discover all built sample executables in the target categories
        find_cmd = " ".join(
            f"/cuda-samples/Samples/{t}" for t in CUDA_SAMPLES_TARGETS.split()
        )
        result = run_container(ssh, l4t_cuda_image["tag"],
            f"find {find_cmd} -maxdepth 2 -type f -executable ! -name '*.sh'")
        assert result.exit_status == 0, f"Failed to list samples: {result.stderr}"
        logger.info(f"CUDA samples built: {result.stdout}")
        roots = tuple(f"/cuda-samples/Samples/{t}/" for t in CUDA_SAMPLES_TARGETS.split())
        samples = [path for path in result.stdout.splitlines()
                   if path.startswith(roots) and not path.endswith("/deviceQuery")]
        assert samples, "No CUDA sample executables besides deviceQuery"

        failed = []
        for sample_path in samples:
            sample_name = os.path.basename(sample_path)
            sample_dir = os.path.dirname(sample_path)
            # Run from sample's own directory so sdkFindFilePath finds .fatbin, .cu, .pgm files
            res = run_container(ssh, l4t_cuda_image["tag"],
                "bash -c " + shlex.quote(f"cd {shlex.quote(sample_dir)} && ./{shlex.quote(sample_name)}"))
            if res.exit_status != 0:
                failed.append(f"FAILED ON SAMPLE: {sample_name} - {res.stdout.strip().split(chr(10))[-1]} | (exit {res.exit_status}): {res.stderr[:200]}")
        assert not failed, f"{len(failed)} CUDA sample(s) failed:\n" + "\n".join(failed)

    @pytest.fixture(scope="class")
    def cudnn_image(self, ssh, hardware_info_session):
        base = get_l4t_jetpack_image()
        if not base:
            pytest.skip("No compatible L4T image configured for cuDNN samples")
        tag = f"l4t-cudnn-tests:{base.rsplit(':', 1)[-1]}"
        build_container_image(ssh, FILE / "Dockerfile.l4t_cudnn", tag,
                              build_args={"L4T_JETPACK_IMAGE": base}, suite_name="cudnn")
        yield tag
        cleanup_container_image(ssh, tag)

    def test_l4t_cudnn_conv_sample(self, ssh, cudnn_image):
        result = run_container(ssh, cudnn_image,
            "bash -c 'cd /usr/src/cudnn_samples_v*/conv_sample && ./conv_sample'")
        assert result.exit_status == 0, f"cuDNN conv_sample failed: {result.stderr}"
        assert "Test PASSED" in result.stdout, f"cuDNN conv_sample did not pass: {result.stdout}"

    def test_l4t_tensorflow_gpu(self, ssh):
        """Test TensorFlow GPU access via TensorFlow container (deviceQuery)."""
        tag = "cuda-tensorflow-qe-tests"
        build_container_image(ssh, FILE / "Dockerfile.tensorflow", tag, suite_name="cuda-tensorflow")
        result = run_container(ssh, tag, "deviceQuery", timeout=300)
        cleanup_container_image(ssh, tag)
        assert result.exit_status == 0, f"TensorFlow GPU test failed: {result.stderr}"
        assert "Result = PASS" in result.stdout, f"TensorFlow deviceQuery did not pass: {result.stdout}"
