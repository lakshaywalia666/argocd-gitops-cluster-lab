import argparse
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


REPO = Path(__file__).resolve().parents[1]
BRANCH = "refs/heads/lab-releases"
KUSTOMIZATION = "deploy/release/kustomization.yaml"


def git(*args, env=None, content=None):
    return subprocess.run(
        ["git", *args], cwd=REPO, env=env, input=content,
        check=True, text=True, stdout=subprocess.PIPE,
    ).stdout.strip()


def publish(image, source):
    git("fetch", "--no-tags", "origin", "refs/heads/main")
    if git("rev-parse", "FETCH_HEAD") != source:
        print("A newer main revision is available. Skipping this release.")
        return

    parent_args = []
    previous = None
    if git("ls-remote", "--heads", "origin", BRANCH):
        git("fetch", "--no-tags", "origin", BRANCH)
        previous = git("rev-parse", "FETCH_HEAD")
        parent_args = ["-p", previous]

    registry_path, digest = image.split("@")
    overlay = git("show", f"{source}:{KUSTOMIZATION}")
    overlay += (
        "\nimages:\n"
        "  - name: gitops-reference\n"
        f"    newName: {registry_path}\n"
        f"    digest: {digest}\n"
    )

    scratch = REPO / "vendor"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="release-", dir=scratch) as work:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(work) / "index")}
        git("read-tree", source, env=env)
        blob = git("hash-object", "-w", "--stdin", content=overlay)
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},{KUSTOMIZATION}", env=env)
        tree = git("write-tree", env=env)

    if previous and git("rev-parse", f"{previous}^{{tree}}") == tree:
        print("This release is already published.")
        return

    commit = git(
        "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit-tree", tree, *parent_args, "-m", f"Release {source}\n\nImage: {image}",
    )
    git("push", "origin", f"{commit}:{BRANCH}")
    print(f"Published {commit} with {image}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Publish a tested image digest to the lab-releases branch.")
    parser.add_argument("image", help="GHCR image reference with its SHA-256 digest")
    parser.add_argument("source", help="source commit on main")
    args = parser.parse_args()
    if not re.fullmatch(r"ghcr\.io/[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}", args.image):
        parser.error("image must be a GHCR reference with a SHA-256 digest")
    if not re.fullmatch(r"[a-f0-9]{40}", args.source):
        parser.error("source must be a Git commit SHA")
    publish(args.image, args.source)
