# /// script
# requires-python = ">=3.12"
# dependencies = ["e2b==2.46.0"]
# ///
"""Builds the sandbox template. Sandboxes run without network, so tools are installed here."""

from e2b import Template, default_build_logger

NAME = "open-minion-sample"

template = Template().from_python_image("3.12").pip_install(["pytest", "ruff"])

Template.build(template, NAME, on_build_logs=default_build_logger())
print(f"built {NAME}")
