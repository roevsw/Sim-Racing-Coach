# Layout computed from the documented field order (AMS2 SharedMemory.h v14,
# as transcribed in Domaslau/AMS2SharedMemoryNet Structures/AMS2Page.cs).
# C sizes: bool/byte=1, char=1, int/uint/float=4. Natural alignment (4 for 4-byte scalars).
PINFO = [("bool","mIsActive",1),("char","mName",64),("float","mWorldPosition",3*4),
         ("float","mCurrentLapDistance",4),("uint","mRacePosition",4),
         ("uint","mLapsCompleted",4),("uint","mCurrentLap",4),("int","mCurrentSector",4)]
def size(fields, align=4):
    off=0; out=[]
    for t,n,sz in fields:
        a = 1 if t in ("bool","byte","char") else align
        if a>1: off = (off + a-1)//a*a
        out.append((off,t,n,sz)); off += sz
    tail = (align - off%align)%align
    return out, off, off+tail

_,pinfo_size,_ = size(PINFO)
P = pinfo_size
F = [("uint","mVersion",4),("uint","mBuildVersionNumber",4),
     ("uint","mGameState",4),("uint","mSessionState",4),("uint","mRaceState",4),
     ("int","mViewedParticipantIndex",4),("int","mNumParticipants",4),
     ("PInfo","mParticipantInfo[64]",64*P),
     ("float","mUnfilteredThrottle",4),("float","mUnfilteredBrake",4),
     ("float","mUnfilteredSteering",4),("float","mUnfilteredClutch",4),
     ("char","mCarName",64),("char","mCarClassName",64),
     ("uint","mLapsInEvent",4),("char","mTrackLocation",64),("char","mTrackVariation",64),
     ("float","mTrackLength",4),
     ("int","mNumSectors",4),                     # v14: replaces v6's "float unknown"
     ("byte","mLapInvalidated",1),
     ("float","mBestLapTime",4),("float","mLastLapTime",4),("float","mCurrentTime",4),
     ("float","mSplitTimeAhead",4),("float","mSplitTimeBehind",4),("float","mSplitTime",4),
     ("float","mEventTimeRemaining",4),("float","mPersonalFastestLapTime",4),
     ("float","mWorldFastestLapTime",4),
     ("float","mCurrentSector1Time",4),("float","mCurrentSector2Time",4),("float","mCurrentSector3Time",4),
     ("float","mFastestSector1Time",4),("float","mFastestSector2Time",4),("float","mFastestSector3Time",4),
     ("float","mPersonalFastestSector1Time",4),("float","mPersonalFastestSector2Time",4),("float","mPersonalFastestSector3Time",4),
     ("float","mWorldFastestSector1Time",4),("float","mWorldFastestSector2Time",4),("float","mWorldFastestSector3Time",4),
     ("uint","mHighestFlagColour",4),("uint","mHighestFlagReason",4),
     ("uint","mPitMode",4),("uint","mPitSchedule",4),
     ("uint","mCarFlags",4),
     ("float","mOilTempCelsius",4),("float","mOilPressureKPa",4),("float","mWaterTempCelsius",4),
     ("float","mWaterPressureKPa",4),("float","mFuelPressureKPa",4),
     ("float","mFuelLevel",4),("float","mFuelCapacity",4),
     ("float","mSpeed",4),("float","mRpm",4),("float","mMaxRPM",4),
     ("float","mBrake",4),("float","mThrottle",4),("float","mClutch",4),("float","mSteering",4),
     ("int","mGear",4),("int","mNumGears",4),("float","mOdometerKM",4),
     ("byte","mAntiLockActive",1),("int","mLastOpponentCollisionIndex",4),
     ("float","mLastOpponentCollisionMagnitude",4),("byte","mBoostActive",1),("float","mBoostAmount",4),
     ("float","mOrientation",12),("float","mLocalVelocity",12),("float","mWorldVelocity",12),
     ("float","mAngularVelocity",12),("float","mLocalAcceleration",12),("float","mWorldAcceleration",12),
     ("float","mExtentsCentre",12),
     ("uint","mTyreFlags",16),("uint","mTerrain",16),("float","mTyreY",16),("float","mTyreRPS",16),
     ("float","mTyreSlipSpeed",16),("float","mTyreTemp",16),("float","mTyreGrip",16),
     ("float","mTyreHeightAboveGround",16),("float","mTyreLateralStiffness",16),("float","mTyreWear",16),
     ("float","mBrakeDamage",16),("float","mSuspensionDamage",16),("float","mBrakeTempCelsius",16),
     ("float","mTyreTreadTemp",16),("float","mTyreLayerTemp",16),("float","mTyreCarcassTemp",16),
     ("float","mTyreRimTemp",16),("float","mTyreInternalAirTemp",16),
     ("uint","mCrashState",4),("float","mAeroDamage",4),("float","mEngineDamage",4),
     ("float","mAmbientTemperature",4),("float","mTrackTemperature",4),("float","mRainDensity",4),
     ("float","mWindSpeed",4),("float","mWindDirectionX",4),("float","mWindDirectionY",4),
     ("float","mCloudBrightness",4),
     # --- v8+ additions ---
     ("uint","mSequenceNumber",4),
     ("float","mWheelLocalPositionY",16),("float","mSuspensionTravel",16),("float","mSuspensionVelocity",16),
     ("float","mAirPressure",16),
     ("float","mEngineSpeed",4),("float","mEngineTorque",4),("float","mWings",8),("float","mHandBrake",4),
     ("float","mCurrentSector1Times",256),("float","mCurrentSector2Times",256),("float","mCurrentSector3Times",256),
     ("float","mFastestSector1Times",256),("float","mFastestSector2Times",256),("float","mFastestSector3Times",256),
     ("float","mFastestLapTimes",256),("float","mLastLapTimes",256),
     ("byte","mLapsInvalidated",64),
     ("uint","mRaceStates",256),("uint","mPitModes",256),
     ("float","mOrientations",768),("float","mSpeeds",256),
     ("char","mCarNames",4096),("char","mCarClassNames",4096),
     ("int","mEnforcedPitStopLap",4),
     ("char","mTranslatedTrackLocation",64),("char","mTranslatedTrackVariation",64),
     ("float","mBrakeBias",4),("float","mTurboBoostPressure",4),
     ("char","mTyreCompound",160),
     ("uint","mPitSchedules",256),("uint","mHighestFlagColours",256),("uint","mHighestFlagReasons",256),
     ("uint","mNationalities",256),("float","mSnowDensity",4),
     # --- AMS2 additions (v10...) ---
     ("float","mSessionDuration",4),("int","mSessionAdditionalLaps",4),
     ("float","mTyreTempLeft",16),("float","mTyreTempCenter",16),("float","mTyreTempRight",16),
     ("uint","mDrsState",4),("float","mRideHeight",16),
     ("uint","mJoyPad0",4),("uint","mDPad",4),
     ("int","mAntiLockSetting",4),("int","mTractionControlSetting",4),
     ("int","mErsDeploymentMode",4),("byte","mErsAutoModeEnabled",1),
     ("float","mClutchTemp",4),("float","mClutchWear",4),
     ("byte","mClutchOverheated",1),("byte","mClutchSlipping",1),
     ("int","mYellowFlagState",4),("byte","mSessionIsPrivate",1),("int","mLaunchStage",4),
]
o,total,rounded = size(F)
print("PInfo size =", pinfo_size)
print("SharedMemory size (raw) =", total, " padded to align 4 =", rounded)
want = ["mVersion","mGameState","mParticipantInfo[64]","mTrackLength","mNumSectors","mLapInvalidated",
        "mCurrentTime","mPitMode","mFuelLevel","mFuelCapacity","mSpeed","mGear","mSteering",
        "mAngularVelocity","mLocalAcceleration","mTyreRPS","mTyreTemp","mTyreWear","mSequenceNumber",
        "mLapsInvalidated","mPitModes","mSpeeds","mTyreTempLeft","mTyreTempCenter","mTyreTempRight"]
d = {n:off for off,t,n,sz in o}
for w in want:
    print(f"  {w:24s} {d[w]:6d}  (0x{d[w]:04X})")
