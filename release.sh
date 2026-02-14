#!/bin/bash
set -euo pipefail

# Get the latest tag in vX.Y.Z format from GitHub
LATEST_TAG=$(gh release list --limit 1 --json tagName --jq '.[0].tagName')

if [[ -z "$LATEST_TAG" ]]; then
  echo "No existing releases found. Starting at v0.0.1"
  NEW_TAG="v0.0.1"
else
  echo "Latest release: $LATEST_TAG"
  # Strip 'v' prefix, split into parts, increment patch
  VERSION="${LATEST_TAG#v}"
  IFS='.' read -r MAJOR MINOR PATCH <<< "$VERSION"
  NEW_PATCH=$((PATCH + 1))
  NEW_TAG="${MAJOR}.${MINOR}.${NEW_PATCH}"
fi

echo "Creating release: $NEW_TAG"

# Generate release notes from commits since last tag
gh release create "$NEW_TAG" \
  --title "Release $NEW_TAG" \
  --generate-notes \
  --target main

echo "Release $NEW_TAG created successfully!"
