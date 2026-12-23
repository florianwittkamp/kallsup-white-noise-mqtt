#!/bin/bash
set -eu
cd "$(dirname "$0")"
output=${1:-audio.dylib}
clang -dynamiclib -fobjc-arc -framework Foundation -framework CoreAudio -framework MediaPlayer audio.m -o "$output.tmp"
mv "$output.tmp" "$output"
