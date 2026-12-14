/* Prints the compiler layout of the AMS2 shared-memory header (CREST2-AMS2's SharedMemory.h).
 * This measures the *header*, not the running game: it runs without AMS2.
 * Build:  gcc -o shm_probe shm_probe.c && ./shm_probe     (x86-64 System V ABI)
 */
#include <stdio.h>
#include <stddef.h>
#include <stdbool.h>
#include "fetched/SharedMemory.h"

#define P(f) printf("%-28s %6zu\n", #f, offsetof(SharedMemory, f))

int main(void)
{
    printf("SHARED_MEMORY_VERSION  %6d\n", (int)SHARED_MEMORY_VERSION);
    printf("sizeof(SharedMemory)   %6zu\n", sizeof(SharedMemory));
    printf("sizeof(ParticipantInfo)%6zu\n", sizeof(ParticipantInfo));
    P(mVersion);
    P(mGameState);
    P(mSessionState);
    P(mViewedParticipantIndex);
    P(mNumParticipants);
    P(mParticipantInfo);
    P(mTrackLength);
    P(mSpeed);
    P(mSequenceNumber);
    P(mLapsInvalidated);
    P(mPitModes);
    P(mSpeeds);
    P(mSessionDuration);
    P(mTyreTempLeft);
    P(mLaunchStage);
    return 0;
}
