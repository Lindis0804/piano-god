# Nhật ký đưa Piano Coach lên GitHub

- Project: `/Users/lehieu/Documents/projects/piano-projects/piano-coach`.
- Repository: `https://github.com/Lindis0804/piano-god.git`.
- Nhánh yêu cầu: `main`.
- Thời gian trong các mục bên dưới dùng UTC+07:00.
- Các lệnh chạy tại thư mục project, trừ khi ghi rõ khác.
- Không đưa virtualenv, cache, file `.band`, ZIP, `log.json` hoặc thông tin đăng nhập vào repo.

## Kiểm tra ban đầu

Các lệnh dưới đây đã chạy trước khi tạo nhật ký:

```bash
pwd
for p in /Users/lehieu/Documents/projects/piano-projects/AGENTS.md /Users/lehieu/Documents/projects/piano-projects/piano-coach/AGENTS.md; do if [ -f "$p" ]; then cat "$p"; fi; done
ls -la
rg --files --hidden -g AGENTS.md -g '!.git' -g '!.venv'
git rev-parse --show-toplevel
git status --short --branch
git remote -v
command -v gh
cat .gitignore
git ls-remote --symref https://github.com/Lindis0804/piano-god.git HEAD refs/heads/main
git config --get user.name
git config --get user.email
git config --get credential.helper
ls -l /opt/homebrew/bin/gh /usr/local/bin/gh /Applications/GitHub\ Desktop.app/Contents/Resources/app/git/bin/git
rg --files --hidden -g '!.venv' -g '!.git' -g '!__pycache__' -g '!*.egg-info' -g '!.pytest_cache' -g '!.ruff_cache'
mktemp -d /tmp/piano-coach-publish.XXXXXX
```

Kết quả: project chưa có `.git` riêng; Git đang nhận repo cha
`/Users/lehieu/Documents/projects`, nhánh `main` chưa có commit. Không có remote
ở repo cha. `gh` không có sẵn; Git dùng credential helper `osxkeychain`.
Không tìm thấy `AGENTS.md` áp dụng trong project.

GitHub đã có nhánh mặc định `main`, commit đầu quan sát được:
`1591bca13a25dfbd025f4131a2cc219a02021955`.
Giữ lịch sử remote và chỉ đưa code của Piano Coach lên; không dùng force push.

## Các lệnh thực thi tiếp theo

Lệnh được ghi trước khi chạy, sau đó bổ sung exit code và output.
Các lệnh được thực thi qua helper `run_logged.py` trong thư mục tạm để tự động ghi nhật ký.

### 2026-12-05T14:46:21.580711+07:00

```bash
git init -b main
```

Exit code: `0`.

```text
Initialized empty Git repository in /Users/lehieu/Documents/projects/piano-projects/piano-coach/.git/
```

### 2026-12-05T14:46:21.622398+07:00

```bash
git remote add origin https://github.com/Lindis0804/piano-god.git
```

Exit code: `0`.

### 2026-12-05T14:46:21.661403+07:00

```bash
git fetch origin
```

Exit code: `0`.

```text
From https://github.com/Lindis0804/piano-god
 * [new branch]      main       -> origin/main
```

### 2026-12-05T14:46:23.722714+07:00

```bash
git ls-tree -r --name-only origin/main
```

Exit code: `0`.

```text
LICENSE
```

### 2026-12-05T14:46:23.760687+07:00

```bash
git log -1 --format=fuller origin/main
```

Exit code: `0`.

```text
commit 1591bca13a25dfbd025f4131a2cc219a02021955
Author:     Lê Đình Hiếu <65070980+Lindis0804@users.noreply.github.com>
AuthorDate: Sat Dec 5 14:43:29 2026 +0700
Commit:     GitHub <noreply@github.com>
CommitDate: Sat Dec 5 14:43:29 2026 +0700

    Initial commit
```

### 2026-12-05T14:46:53.089425+07:00

```bash
git reset --mixed origin/main
```

Exit code: `0`.

```text
Unstaged changes after reset:
D	LICENSE
```

### 2026-12-05T14:46:53.128534+07:00

```bash
git restore --source=origin/main --worktree -- LICENSE
```

Exit code: `0`.

### 2026-12-05T14:46:53.215021+07:00

```bash
.venv/bin/python -c 'from pathlib import Path; p = Path(".gitignore"); p.write_text(p.read_text() + "\n# Local OS files and environment configuration\n.DS_Store\n.env\n.env.*\n!.env.example\n")'
```

Exit code: `0`.

### 2026-12-05T14:46:53.289648+07:00

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python -m pytest -q -p no:cacheprovider
```

Exit code: `0`.

```text
...................                                                      [100%]
19 passed in 0.18s
```

### 2026-12-05T14:46:53.928953+07:00

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python manage.py check
```

Exit code: `0`.

```text
System check identified no issues (0 silenced).
```

### 2026-12-05T14:46:54.150312+07:00

```bash
.venv/bin/python -m ruff check --no-cache src tests
```

Exit code: `0`.

```text
All checks passed!
```

### 2026-12-05T14:46:54.223910+07:00

```bash
git add .gitignore .vscode README.md manage.py pyproject.toml src/piano_coach tests documents
```

Exit code: `0`.

### 2026-12-05T14:46:54.265913+07:00

```bash
git diff --cached --check
```

Exit code: `0`.

### 2026-12-05T14:46:54.297936+07:00

```bash
git diff --cached --stat
```

Exit code: `0`.

```text
.gitignore                    |  21 +++
 .vscode/extensions.json       |   3 +
 .vscode/launch.json           |  23 +++
 .vscode/settings.json         |   4 +
 README.md                     | 180 ++++++++++++++++++++++
 documents/flow.html           | 243 ++++++++++++++++++++++++++++++
 documents/git_repo.md         | 180 ++++++++++++++++++++++
 manage.py                     |   9 ++
 pyproject.toml                |  33 ++++
 src/piano_coach/__init__.py   |   1 +
 src/piano_coach/analyzer.py   | 340 ++++++++++++++++++++++++++++++++++++++++++
 src/piano_coach/archive.py    | 131 ++++++++++++++++
 src/piano_coach/cli.py        |  65 ++++++++
 src/piano_coach/errors.py     |  10 ++
 src/piano_coach/result_log.py |  34 +++++
 src/piano_coach/settings.py   |  34 +++++
 src/piano_coach/uploads.py    |  20 +++
 src/piano_coach/urls.py       |   9 ++
 src/piano_coach/views.py      |  82 ++++++++++
 src/piano_coach/wsgi.py       |   6 +
 tests/conftest.py             |  10 ++
 tests/test_upload.py          | 215 ++++++++++++++++++++++++++
 22 files changed, 1653 insertions(+)
```

### 2026-12-05T14:46:54.329590+07:00

```bash
git status --short --branch
```

Exit code: `0`.

```text
## main
A  .gitignore
A  .vscode/extensions.json
A  .vscode/launch.json
A  .vscode/settings.json
A  README.md
A  documents/flow.html
AM documents/git_repo.md
A  manage.py
A  pyproject.toml
A  src/piano_coach/__init__.py
A  src/piano_coach/analyzer.py
A  src/piano_coach/archive.py
A  src/piano_coach/cli.py
A  src/piano_coach/errors.py
A  src/piano_coach/result_log.py
A  src/piano_coach/settings.py
A  src/piano_coach/uploads.py
A  src/piano_coach/urls.py
A  src/piano_coach/views.py
A  src/piano_coach/wsgi.py
A  tests/conftest.py
A  tests/test_upload.py
```

### 2026-12-05T14:47:13.049973+07:00

```bash
git add documents/git_repo.md
```

Exit code: `0`.

### 2026-12-05T14:47:13.086766+07:00

```bash
git commit -m 'Add Django GarageBand analysis service and documentation'
```

Exit code: `0`.

```text
[main 42b93d0] Add Django GarageBand analysis service and documentation
 22 files changed, 1737 insertions(+)
 create mode 100644 .gitignore
 create mode 100644 .vscode/extensions.json
 create mode 100644 .vscode/launch.json
 create mode 100644 .vscode/settings.json
 create mode 100644 README.md
 create mode 100644 documents/flow.html
 create mode 100644 documents/git_repo.md
 create mode 100644 manage.py
 create mode 100644 pyproject.toml
 create mode 100644 src/piano_coach/__init__.py
 create mode 100644 src/piano_coach/analyzer.py
 create mode 100644 src/piano_coach/archive.py
 create mode 100644 src/piano_coach/cli.py
 create mode 100644 src/piano_coach/errors.py
 create mode 100644 src/piano_coach/result_log.py
 create mode 100644 src/piano_coach/settings.py
 create mode 100644 src/piano_coach/uploads.py
 create mode 100644 src/piano_coach/urls.py
 create mode 100644 src/piano_coach/views.py
 create mode 100644 src/piano_coach/wsgi.py
 create mode 100644 tests/conftest.py
 create mode 100644 tests/test_upload.py
```

### 2026-12-05T14:47:13.131593+07:00

```bash
git push -u origin main
```

Exit code: `0`.

```text
To https://github.com/Lindis0804/piano-god.git
   1591bca..42b93d0  main -> main
branch 'main' set up to track 'origin/main'.
```

### 2026-12-05T14:47:15.722390+07:00

```bash
git remote set-head origin -a
```

Exit code: `0`.

```text
origin/HEAD set to main
```

### 2026-12-05T14:47:18.825891+07:00

```bash
git ls-remote --symref origin HEAD refs/heads/main
```

Exit code: `0`.

```text
ref: refs/heads/main	HEAD
42b93d032bc60c3ba9ada5c229c877471482597f	HEAD
42b93d032bc60c3ba9ada5c229c877471482597f	refs/heads/main
```

### 2026-12-05T14:47:19.812032+07:00

```bash
git rev-parse HEAD
```

Exit code: `0`.

```text
42b93d032bc60c3ba9ada5c229c877471482597f
```

## Kết quả phát hành project

- Đã push thành công commit `42b93d032bc60c3ba9ada5c229c877471482597f` lên `origin/main`.
- GitHub trả `HEAD -> refs/heads/main`: nhánh mặc định là `main`.
- Giữ nguyên lịch sử và `LICENSE` của remote; không force push.
- 19 test đạt; Django system check và Ruff đều đạt.

## Phát hành bản nhật ký hoàn chỉnh

Những lệnh cuối dưới đây được ghi trước khi thực thi để chính nhật ký có thể nằm
trong commit được push. Kết quả của lần push nhật ký cuối không thể ghi ngược vào
chính commit đó; trạng thái cuối được kiểm tra bằng các lệnh Git bên dưới.

```bash
git add documents/git_repo.md
git diff --cached --check
git commit -m 'Document GitHub publication commands and verification'
git push origin main
git status --short --branch
git ls-remote --symref origin HEAD refs/heads/main
git rev-parse HEAD
git diff --quiet origin/main HEAD
git diff --quiet
git diff --cached --quiet
```

## Bảo vệ nhánh `main`

Lệnh dưới đây cấu hình GitHub branch protection cho `Lindis0804/piano-god:main`.
Mọi thay đổi phải đi qua pull request; chưa bắt buộc approval hay status check
vì repo hiện chưa ghi nhận reviewer hoặc CI check. Quy tắc áp dụng cả với admin,
đồng thời cấm force-push và xóa nhánh. Cần GitHub CLI (`gh`) đã đăng nhập bằng
tài khoản có quyền admin trên repository.

```bash
gh api \
  --method PUT \
  repos/Lindis0804/piano-god/branches/main/protection \
  --input - <<'JSON'
{
  "required_status_checks": null,
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "dismiss_stale_reviews": true,
    "required_approving_review_count": 0
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON

gh api repos/Lindis0804/piano-god/branches/main/protection
```

`required_approving_review_count: 0` vẫn yêu cầu pull request nhưng cho phép
merge mà không cần reviewer. Nếu sau này có reviewer hoặc CI, hãy nâng số
approval và khai báo status checks trước khi coi `main` là nhánh cần review bắt
buộc.
