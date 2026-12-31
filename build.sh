#!/bin/bash
set -e
# macOS Full Build Script for SceneGIF (uses SceneGIF.spec as single source of truth)
echo "Cleaning previous builds..."
rm -rf build dist

echo "Building SceneGIF App for macOS via SceneGIF.spec..."
python3 -m PyInstaller --noconfirm SceneGIF.spec

echo "Build complete! App is in dist/SceneGIF.app"
