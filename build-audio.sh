#!/bin/bash
set -eu
cd "$(dirname "$0")"
clang -dynamiclib -fobjc-arc -framework Foundation -framework CoreAudio -framework MediaPlayer audio.m -o audio.dylib.tmp
mv audio.dylib.tmp audio.dylib
