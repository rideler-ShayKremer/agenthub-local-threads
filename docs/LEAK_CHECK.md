# Leak check

This repository is public. Every push must pass this check. It looks at the whole history of what you push, so also at files that a later commit deleted:

1. **Allowed files.** Every path must be in [`tools/allowed_files.txt`](../tools/allowed_files.txt).
2. **Secrets.** [gitleaks](https://github.com/gitleaks/gitleaks) must find nothing in any file version, commit message or pushed tag message.

The same check runs on GitHub for every push and pull request. GitHub sees a push only after it is public, so the check on your computer is the one that prevents a leak.

## Set up, once per clone

You need Git, Python 3.10 or newer, and gitleaks. With [Go](https://go.dev/dl/), install the version that GitHub uses:

    go install github.com/zricethezav/gitleaks/v8@v8.30.1

Then turn on the check before each push:

    git config core.hooksPath .githooks

## Run it yourself

Commit first, because the check reads commits and not your working folder.

    python -I -B tools/leak_check.py
    python -I -B tools/test_leak_check.py

The first command checks the current branch. The second tests the check itself with made-up secrets.

## When it fails

- **`not in tools/allowed_files.txt`**: if the file may be public, add its exact path in the same change. If not, take it out of the commits, not only out of the folder. Keep the lines of files that you delete or rename.
- **`possible secret`**: the message gives the rule, file, commit and line, never the secret. If it is real and was ever pushed, replace the secret at its provider first. Then take it out of the commits.
- **A false alarm**: add `finding:RULE:OBJECT` to `tools/allowed_files.txt`, with the rule and object from the message. This allows that one rule in that one version of the file.
- **`COULD NOT RUN`**: nothing was checked. The message says what is missing.

`git push --no-verify` skips the check on your computer. Do not use it here.

## What it cannot see

It does not recognise names, private conversations or text inside a picture. Look at each new file yourself before you add it to the list. It also cannot know every kind of secret.
