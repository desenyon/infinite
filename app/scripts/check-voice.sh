#!/bin/bash
# Generates local, synthetic speech without playing it or requesting microphone access.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export INFINITE_AUDIO="$work/clips" INFINITE_STREAM="$work"
mkdir "$INFINITE_AUDIO"
for speaker in Samantha Daniel Karen; do
    say -v "$speaker" -o "$INFINITE_AUDIO/$speaker.aiff" '[[slnc 450]] Hey Infinite, show my sessions. [[slnc 900]]'
done
say -v Samantha -o "$INFINITE_AUDIO/ignore.aiff" '[[slnc 450]] Show my sessions. [[slnc 950]]'
say -v Daniel -o "$INFINITE_AUDIO/ignore-b.aiff" '[[slnc 450]] Infinite possibilities. [[slnc 950]]'
say -v Karen -o "$INFINITE_AUDIO/ignore-c.aiff" '[[slnc 450]] They said hey Infinite, open the notch. [[slnc 950]]'
say -v Samantha -o "$work/continuous.aiff" '[[slnc 450]] Hey Infinite, show my sessions. [[slnc 3300]]'
say -v Samantha -o "$work/natural.aiff" '[[slnc 450]] Hey Infinite, show me my sessions. [[slnc 3300]]'
say -v Daniel -o "$work/browser.aiff" '[[slnc 450]] Hey Infinite, open Chrome and find my LinkedIn. [[slnc 4200]]'
say -v Daniel -o "$work/paused.aiff" '[[slnc 450]] Hey Infinite. [[slnc 1200]] Show my sessions. [[slnc 3300]]'
say -v Samantha -o "$work/ambient.aiff" '[[slnc 400]] I think we should take a break. [[slnc 1800]] Hey Infinite, show my sessions. [[slnc 2000]]'
say -v Samantha -o "$work/thinking.aiff" '[[slnc 450]] Hey Infinite, find my notes from yesterday. [[slnc 8200]] And summarize the meeting. Send it. [[slnc 3800]]'
say -v Samantha -o "$work/automatic.aiff" '[[slnc 450]] Hey Infinite, find my notes from yesterday and [[slnc 1900]] summarize the meeting. [[slnc 4400]]'
say -v Samantha -o "$work/files.aiff" '[[slnc 450]] Hey Infinite, list files. [[slnc 4700]]'
swift test -Xswiftc -plugin-path -Xswiftc "$(dirname "$(xcrun --find swift)")/../lib/swift/host/plugins/testing" "$@"
