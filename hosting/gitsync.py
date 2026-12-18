"""衝突時以 GitHub 遠端為主 (沿用 git_sync.py 的行為)。

啟動指令的 `git pull` 遇到衝突只會失敗並留下半套合併，這裡負責收拾。
token 透過環境變數交給 git，不寫進 .git/config，也不會出現在錯誤訊息。
"""
from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path


class GitSyncError(RuntimeError):
    pass


def _git(root: Path, *args: str, check: bool = True, timeout: int = 120) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
            GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}",
        )
    try:
        result = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise GitSyncError(f"git {args[0]} 無法完成: {type(e).__name__}") from None
    if check and result.returncode != 0:
        raise GitSyncError(f"git {' '.join(args)} 失敗:\n{result.stderr}")
    return result


def sync(root: Path, branch: str) -> None:
    if not (root / ".git").is_dir():
        url = os.getenv("GIT_REPO_URL", "").strip()
        if not url:
            print("! 不是 git repository 且未設定 GIT_REPO_URL，略過同步")
            return
        _git(root, "init")
        _git(root, "remote", "add", "origin", url)
        _git(root, "fetch", "origin", branch)
        _git(root, "checkout", "-f", "-B", branch, f"origin/{branch}")
    else:
        _git(root, "merge", "--abort", check=False)
        _git(root, "fetch", "origin", branch)
        if _git(root, "merge", f"origin/{branch}", "--no-edit", check=False).returncode != 0:
            print("! 合併衝突，放棄本地變更，以 GitHub 遠端為主")
            _git(root, "merge", "--abort", check=False)
            _git(root, "reset", "--hard", f"origin/{branch}")
            _git(root, "clean", "-fd")  # 尊重 .gitignore
    print(f"✓ 原始碼版本 {_git(root, 'rev-parse', '--short', 'HEAD').stdout.strip()}")
