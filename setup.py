"""Bundle the same defaults used by a source checkout in installed wheels."""
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithDefaults(build_py):
    def run(self):
        super().run()
        if self.editable_mode:
            return
        dest = Path(self.build_lib) / "harness" / "_defaults"
        for name in ("models.yaml", "templates/*.md", "templates/mcp.json", "templates/skills/*/SKILL.md"):
            for src in Path(".").glob(name):
                self.mkpath(str((dest / src).parent))
                self.copy_file(str(src), str(dest / src))


setup(cmdclass={"build_py": BuildWithDefaults})
