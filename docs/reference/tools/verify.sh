#!/usr/bin/env bash
# Reproduction for secondmonitor-ams2-connector.md
# Fetches every cited file at the pinned commit and checks it byte-for-byte against a
# shallow clone, then compiles the AMS2 shared-memory header and prints its layout.
# Needs: git, curl, gcc. Writes only under ./.scratch.
set -euo pipefail
H=9681a17d2532a08c19459046bcdb15e2c07650c7
REPO=https://gitlab.com/winzarten/SecondMonitor.git
mkdir -p .scratch && cd .scratch

if [ ! -d sm/.git ]; then
  git clone --depth 1 --filter=blob:none --no-checkout "$REPO" sm
  ( cd sm
    git sparse-checkout init --cone
    git sparse-checkout set Connectors/AMS2Connector Connectors/PCars2Connector Timing \
      Foundation/Connectors Foundation/DataModel
    git checkout HEAD )
fi
( cd sm && git log -1 --format='clone HEAD: %H %ad %s' --date=iso )

FILES=(
  Connectors/AMS2Connector/Ams2Connector.cs
  Connectors/AMS2Connector/DataConvertor/Ams2DataConvertor.cs
  Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs
  Connectors/AMS2Connector/AMS2SimSetting.cs
  Connectors/PCars2Connector/PCars2Connector.cs
  Timing/Timing.Common/SessionTiming/Drivers/DriverTiming.cs
  Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInfo.cs
  Timing/Timing.Common/SessionTiming/Drivers/Lap/PitStop/PitStopInfo.cs
  Timing/Timing.Common/SessionTiming/Drivers/Lap/FinishCondition/Ams2TimeTrialFirstLapCondition.cs
  Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInvalidationReasonKind.cs
  Timing/Timing.Common/TimingCommonModule.cs
  Foundation/Connectors/AbstractGameConnector.cs
  Foundation/Connectors/SharedMemory/MappedBuffer.cs
  Foundation/DataModel/Snapshot/SimulatorSourceInfo.cs
  LICENSE
)
mkdir -p fetched
for f in "${FILES[@]}"; do
  out="fetched/$(echo "$f" | tr '/' '_')"
  code=$(curl -s -w '%{http_code}' -o "$out" "https://gitlab.com/winzarten/SecondMonitor/-/raw/$H/$f")
  if cmp -s "$out" "sm/$f"; then verdict=identical; else verdict=DIFFERS; fi
  printf '%s %-9s %s %s\n' "$code" "$verdict" "$(sha256sum "$out" | cut -c1-16)" "$f"
done

# AMS2-side header (SMS struct as carried by an AMS2 project) and its compiled layout.
curl -s -o fetched/SharedMemory.h https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h
printf 'header sha256 %s\n' "$(sha256sum fetched/SharedMemory.h | cut -d' ' -f1)"
grep -n 'SHARED_MEMORY_VERSION' fetched/SharedMemory.h
cp ../shm_probe.c .
gcc -o shm_probe shm_probe.c && ./shm_probe | tee shm_probe.txt
