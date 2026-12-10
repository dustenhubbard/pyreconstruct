# Release channels

Two apps install side by side, each with its own update feed:

| App | Channel | Serves |
| --- | --- | --- |
| PyReconstruct | Stable | the newest published stable release |
| PyReconstruct Dev | Nightly | the newest published pre-release |

The channel follows the app. It is not a per-series choice. Use
the **Help** menu's download link to install the other app. Installing Dev
keeps the stable app available for everyday work.

The updater reads GitHub Releases from the repository named in `GITHUB_REPO`
(`PyReconstruct/modules/backend/updater/updater.py`). Both feeds skip drafts.
Nightly also excludes the retired rolling release tagged `prerelease`.
Neither feed offers a release from the other channel. If no pre-release is
published, Dev reports that no Nightly update is available.

For Stable, `pick_release` takes the first matching release in GitHub's
feed. For Nightly, it selects the highest tag version among published
pre-releases, not the first one listed. It then compares the selected
version with the installed version using PEP 440 ordering:

```text
1.24.0 < 1.25.0.dev202610151111 < 1.25.0
```

Windows and macOS installers must also match the app's flavor. Dev assets
carry `-Dev`; the stable app never offers those assets.

## Tags and versions

| Channel | Tag | Example |
| --- | --- | --- |
| Stable | `vX.Y.Z` | `v1.23.0` |
| Nightly | `vX.Y.Z.devYYYYMMDDHHMM` | `v1.25.0.dev202610151111` |

The nightly base defaults to the next minor release after the newest stable.
The date and time are UTC. `setuptools-scm` derives the embedded version from
the tag, and the build checks that they agree. Asset names use the version
without the leading `v`.

## The nightly build

`.github/workflows/nightly.yml` is scheduled to check `main` daily at
00:17 UTC. GitHub can start a scheduled run hours late, so the build may land
later. If there are new commits since the last release on either channel,
it tags `main` and explicitly dispatches `build-installers.yml` on that tag. The explicit
workflow dispatch is necessary because a tag pushed with `GITHUB_TOKEN`
does not trigger another workflow through a push event.

To run it by hand:

```bash
gh workflow run nightly.yml --repo dustenhubbard/pyreconstruct --ref main
```

An optional `version` input sets a different base version, such as a planned
major release. A run skips if its exact minute-stamped tag already exists,
or if `main` has no commits since the newest stable or published nightly.
Later runs on the same UTC date can create another nightly.

Under the default draft policy, a successful nightly publishes immediately
as a GitHub pre-release and never becomes Latest. Its release body opens
with every change since the newest stable in its history, one line per item:
the `changelog.d` fragments on `main`, anything under `[Unreleased]` in
`CHANGELOG.md`, and a release section already written there ahead of its
tag, collated by `scripts/changes_since_stable.py` with the same code a
stable release uses, reading everything and writing nothing. Below that is
GitHub's generated change list, compared with the previous nightly in its
history, or with that stable for the first nightly. Only tags in the built
commit's history count, so rebuilding an older nightly after a newer release
exists still measures it from its own baseline. Nightlies do not require a
`WHATS_NEW.md` section and skip the
in-app What's New popup. `Help` > `What's new` in PyReconstruct Dev shows the newest
stable section at or below the nightly's base version, with a line above it
that links the nightly's own release page as the live changelog.

A failed build leaves its tag in place. An unpublished tag does not suppress
later runs: the next scheduled run can retry those commits under a new tag.
To rebuild the existing tag, rerun the installer workflow, replacing the
example below with the failed tag:

```bash
gh workflow run build-installers.yml --repo dustenhubbard/pyreconstruct \
  --ref v1.25.0.dev202610151111
```

## Stable releases

A clean `vX.Y.Z` tag builds the stable app. A stable release promotes a
nightly that has been installed and used. Merge one pull request that adds the
approved `## [X.Y.Z]` section to both `CHANGELOG.md` and `WHATS_NEW.md`, merge
nothing else, then run `promote-stable.yml` from `main`:

```bash
gh workflow run promote-stable.yml --ref main -f nightly=v1.25.0.dev202610151111
```

A blank `nightly` promotes the newest nightly, and a blank `version` uses the
nightly's base version. The workflow fails unless both notes files have the
section and nothing but the notes changed on `main` since the nightly. Then it
puts an annotated `vX.Y.Z` tag on `main` and dispatches `build-installers.yml`
on it.

If `main` has moved past the nightly, promote the next nightly instead. To
ship a fix without the other work, land the fix on `main`, cut a release
branch from the nightly tag or the stable tag being fixed, cherry-pick the fix,
add the notes sections, and push the tag by hand. A tag pushed with your own
token starts the build by itself:

```bash
git switch -c release/1.25.1 v1.25.0
# Cherry-pick the fix and add the ## [1.25.1] notes sections.
git push origin release/1.25.1
git tag -a v1.25.1 -m "Stable v1.25.1"
git push origin v1.25.1
```

The stable tag must be annotated. Nightly tags are annotated, and
`git describe` prefers an annotated tag over a lightweight one on the same
commit. A lightweight `v1.25.0` on a nightly's commit therefore resolves to
that nightly's `.devYYYYMMDDHHMM` version, and the version check in
`build-installers.yml` fails every build.

`build-installers.yml` uses `STAGE_RELEASE_AS_DRAFT` to decide when a release
becomes public:

| Value | Effect |
| --- | --- |
| unset or `auto` | stage Stable as a draft; publish Nightly immediately |
| `true` | always stage a draft |
| `false` | publish immediately |

Under `auto`, inspect the stable draft before publishing:

1. Confirm all 21 assets when every installer and update file is available.
   Nine are release files: Windows Setup, the Windows update archive
   (`-update-windows-x86_64.tar.xz`) and its `.tree.json`, both macOS disk
   images and their update `.tree.json` files, the Linux installer tarball,
   and the AppImage. Each has a `.sha256` file. The other three are
   `update-manifest.json`, `SHA256SUMS`, and `SHA256SUMS.minisig`. The build
   leaves out an AppImage that failed its distribution tests, a Windows
   update payload that failed its swap test, and a macOS update tree that
   did not build, so a shorter list names the step to check.
2. Check the notes against the matching `WHATS_NEW.md` section and confirm
   the compare link.
3. Publish the draft as Latest.
4. Review and merge the pull request that `download-links-bump.yml` opens
   when the release is published. It moves the stable download links and
   version text in `README.md`, `docs/index.md`, and `docs/USER_GUIDE.md`.

The PyPI workflow is separate and runs only by manual dispatch. An installer
release does not publish to PyPI.

## Retention

`prune-nightlies.yml` runs after a release is published. Installer builds
also dispatch it explicitly, because a publish performed with the workflow
token does not trigger the release event workflow.

The retention helper removes published nightlies whose base version has
been overtaken by Stable. Of the remaining nightlies, it keeps the newest
seven. It also recognizes the retired `vX.Y.Z-beta-N` tags for cleanup of
releases overtaken by Stable. Drafts and stable releases are excluded.
This cleanup deletes releases and assets but retains Git tags.

The installer workflow has a separate same-version cleanup for stable
releases published directly rather than staged as drafts. That path also retains
Git tags. Publishing a staged stable instead triggers `prune-nightlies.yml`.

Pruning does not move Dev users onto Stable. The apps keep their own feeds;
open the stable app to use a stable release.

## Build checks

- Release jobs fetch full history and tags so version discovery works.
- The Linux installer pins its source to the release tag.
- Build concurrency is scoped per platform and ref, so one matrix leg does
  not cancel the others.
