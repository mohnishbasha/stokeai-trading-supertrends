#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Auto-merge for chore pull requests (ADR-139), called by .github/workflows/automerge.yml (pr)
# and .github/workflows/automerge-sweep.yml (sweep).
#
#   automerge.sh pr      one pull request, from the event (env: TITLE BASE DRAFT LABELS AUTHOR
#                        PR_URL OWNER HAS_AUTOMERGE_TOKEN)
#   automerge.sh sweep   every open pull request into develop or staging (env: REPO OWNER
#                        HAS_AUTOMERGE_TOKEN)
#
# Eligible: into develop or staging, not a draft, no `no-automerge` label, and either
#   - opened by the repository owner with a `chore:` or `chore(scope):` title, or
#   - opened by Dependabot with a `chore(deps...): Bump X from A to B` title where the first
#     number of the version does not change (patch and minor updates; majors wait for a person).
# Eligible pull requests get GitHub auto-merge with a merge commit; GitHub merges once the
# required checks pass. Anything else has auto-merge turned off. Staging needs AUTOMERGE_TOKEN
# (a GITHUB_TOKEN merge would not run release-images), so the pr mode, which never has it (a
# pull_request workflow gets no secrets), leaves staging to the sweep. The sweep also moves
# auto-merge that the pr mode turned on with GITHUB_TOKEN over to AUTOMERGE_TOKEN, so the merge
# starts the push workflows. Branch protection requires branches to
# be up to date, so the sweep also brings one eligible pull request that is behind its base up
# to date when no other eligible one is still running checks (Dependabot: "@dependabot rebase";
# owner: `gh pr update-branch`). That needs AUTOMERGE_TOKEN, so the new commits run the checks.
# Titles and labels are data: they are matched, never evaluated.
set -euo pipefail

CHORE='^chore(\([^)]*\))?!?: '
BUMP='^chore\(deps[^)]*\): [Bb]ump .+ from v?([0-9]+)[^ ]* to v?([0-9]+)[^ ]*'

# Sets REASON to why a pull request is not eligible, or to "" when it is.
check() { # title base draft labels author
  local title=$1 base=$2 draft=$3 labels=$4 author=$5
  REASON=""
  if [[ $base != develop && $base != staging ]]; then
    REASON="base $base is not develop or staging"
  elif [[ $draft == true ]]; then
    REASON="draft"
  elif [[ ",$labels," == *",no-automerge,"* ]]; then
    REASON="labelled no-automerge"
  elif [[ $author == "$OWNER" ]]; then
    [[ $title =~ $CHORE ]] || REASON="title is not a chore"
  elif [[ $author == "dependabot[bot]" || $author == "app/dependabot" ]]; then
    if [[ ! $title =~ $BUMP ]]; then
      REASON="not a single Dependabot version bump"
    elif [[ ${BASH_REMATCH[1]} != "${BASH_REMATCH[2]}" ]]; then
      REASON="major version update"
    fi
  else
    REASON="author is not the owner or Dependabot"
  fi
  if [[ -z $REASON && $base == staging && $HAS_AUTOMERGE_TOKEN != true ]]; then
    REASON="staging needs the AUTOMERGE_TOKEN secret"
  fi
}

one_pr() {
  : "${TITLE?}" "${BASE?}" "${DRAFT?}" "${LABELS?}" "${AUTHOR?}" "${PR_URL?}"
  check "${TITLE}" "${BASE}" "${DRAFT}" "${LABELS}" "${AUTHOR}"
  if [[ $REASON == "staging needs the AUTOMERGE_TOKEN secret" ]]; then
    echo "Staging pull request $PR_URL is left to the sweep, which has AUTOMERGE_TOKEN."
    return 0
  elif [[ -n $REASON ]]; then
    echo "Auto-merge off for $PR_URL: $REASON."
    gh pr merge --disable-auto "$PR_URL" 2>/dev/null || true
    return 0
  fi
  gh pr merge --auto --merge "$PR_URL"
  echo "Auto-merge on (merge commit) for $PR_URL into $BASE."
}

sweep() {
  local list number url base author draft labels state auto title
  local busy="" next_url="" next_author="" next_number=""
  list=$(gh pr list -R "$REPO" --state open --limit 100 \
    --json number,url,baseRefName,author,isDraft,labels,mergeStateStatus,autoMergeRequest,title \
    --jq 'sort_by(.number) | .[] | [.number, .url, .baseRefName, .author.login, .isDraft,
      ([.labels[].name] | join(",")), .mergeStateStatus, (.autoMergeRequest.enabledBy.login // ""),
      .title] | map(tostring) | join("\u001f")')
  # Fields are split on the unit separator, not tabs: `read` merges runs of tab, so an empty
  # labels field would shift every field after it.
  while IFS=$'\x1f' read -r number url base author draft labels state auto title; do
    [[ -n ${number:-} ]] || continue
    check "$title" "$base" "$draft" "$labels" "$author"
    if [[ -n $REASON ]]; then
      echo "#$number skipped: $REASON."
      if [[ $base == staging && $REASON == staging* ]]; then
        echo "::warning::#$number into staging needs the AUTOMERGE_TOKEN secret: a GITHUB_TOKEN merge would not run release-images. Merge it by hand (merge commit) or add the secret."
      fi
      continue
    fi
    # $auto is who turned auto-merge on ("" when it is off).
    if [[ -z $auto ]]; then
      gh pr merge --auto --merge "$url"
      echo "#$number auto-merge on."
    elif [[ $auto == github-actions* && $HAS_AUTOMERGE_TOKEN == true ]]; then
      gh pr merge --disable-auto "$url"
      gh pr merge --auto --merge "$url"
      echo "#$number auto-merge moved to AUTOMERGE_TOKEN."
    fi
    case $state in
      BEHIND) [[ -n $next_url ]] || { next_url=$url next_author=$author next_number=$number; } ;;
      DIRTY) echo "#$number has conflicts; left for its author (Dependabot rebases on its own)." ;;
      *) busy=$number ;;
    esac
  done <<< "$list"
  # Bring one pull request up to date at a time: updating every one at once reruns the checks
  # on all of them after each merge.
  if [[ -z $next_url ]]; then
    return 0
  elif [[ -n $busy ]]; then
    echo "#$next_number is behind; waiting for #$busy to finish first."
  elif [[ $HAS_AUTOMERGE_TOKEN != true ]]; then
    echo "#$next_number is behind; updating it needs AUTOMERGE_TOKEN."
  elif [[ $next_author == "$OWNER" ]]; then
    gh pr update-branch "$next_url"
    echo "#$next_number updated from its base."
  else
    gh pr comment "$next_url" --body "@dependabot rebase"
    echo "#$next_number: asked Dependabot to rebase."
  fi
}

case "${1:-}" in
  pr) one_pr ;;
  sweep) sweep ;;
  *) echo "usage: $0 pr|sweep" >&2; exit 2 ;;
esac
