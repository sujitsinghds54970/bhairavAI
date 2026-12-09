from e2b import Template

from src.core.config import get_settings

PYTHON_PACKAGES = [
    "manim>=0.18",
    "moviepy>=2.1",
    "python-pptx>=1.0",
    "matplotlib>=3.9",
    "pandas>=2.2",
    "plotly>=5.24",
    "duckdb>=1.2",
    "scikit-learn>=1.5",
    "sympy>=1.13",
    "seaborn>=0.13",
    "openpyxl>=3.1",
]
APT_PACKAGES = [
    "build-essential",
    "ffmpeg",
    "libcairo2-dev",
    "libffi-dev",
    "libjpeg-dev",
    "libpango1.0-dev",
    "pkg-config",
    "zlib1g-dev",
]


def main() -> None:
    settings = get_settings()
    if not settings.e2b_api_key:
        raise RuntimeError("Configure E2B_API_KEY before building the content template.")

    template = (
        Template()
        .from_python_image("3.12")
        .apt_install(APT_PACKAGES, no_install_recommends=True)
        .pip_install(PYTHON_PACKAGES)
    )
    build = Template.build(
        template,
        name=settings.e2b_template,
        api_key=settings.e2b_api_key,
    )
    print(f"Built E2B content template {settings.e2b_template!r}: {build}")


if __name__ == "__main__":
    main()
