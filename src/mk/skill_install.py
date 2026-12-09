"""Copy the bundled skill into Claude Code and Codex skill folders."""
from __future__ import annotations

import os
from importlib import resources
from pathlib import Path

from mk.out import Out

SKILL_NAME = "master-keyframe"
FILES = ("SKILL.md", "commands.md", "fixing.md", "people.md", "finishing.md")


def targets(which: str) -> dict[str, Path]:
    home = Path(os.environ.get("MK_SKILL_HOME") or Path.home())
    roots = {"claude": home / ".claude" / "skills", "codex": home / ".codex" / "skills"}
    return {name: path / SKILL_NAME for name, path in roots.items() if which in {name, "both"}}


def install(which: str) -> Out:
    out = Out(data={})
    bundle = resources.files("mk") / "skill"
    for name, folder in targets(which).items():
        folder.mkdir(parents=True, exist_ok=True)
        for file in FILES:
            (folder / file).write_text((bundle / file).read_text(encoding="utf-8"), encoding="utf-8")
        out.data[name] = str(folder)
        out.add(f"{name:<6} {folder}")
    out.add("새 대화부터 스킬이 보입니다. 업데이트 뒤에는 mk install-skill 을 다시 부르세요.")
    out.next = ["mk status"]
    return out
