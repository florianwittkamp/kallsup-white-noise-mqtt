#import <CoreAudio/CoreAudio.h>
#import <MediaPlayer/MediaPlayer.h>


static UInt32 readProperty(AudioObjectID id, AudioObjectPropertySelector key,
                           AudioObjectPropertyScope scope, void *out, UInt32 size) {
    AudioObjectPropertyAddress addr = {key, scope, kAudioObjectPropertyElementMain};
    return AudioObjectGetPropertyData(id, &addr, 0, NULL, &size, out) == noErr ? size : 0;
}

// Fail closed if there is no configured address or no unique matching output.
AudioDeviceID speakerOutput(void) {
    @autoreleasepool {
        const char *raw = getenv("KALLSUP_ADDRESS");
        if (!raw) return 0;
        NSString *address = [NSString stringWithUTF8String:raw];
        if (address.length != 17) return 0;
        NSString *uid = [[address stringByReplacingOccurrencesOfString:@":" withString:@"-"]
            stringByAppendingString:@":output"];
        AudioDeviceID found = 0;
        AudioDeviceID devices[256];
        UInt32 count = readProperty(kAudioObjectSystemObject,kAudioHardwarePropertyDevices,
                                    kAudioObjectPropertyScopeGlobal,devices,sizeof devices);
        int matches = 0;
        for (int i=0; i<count/sizeof(AudioDeviceID); i++) {
            AudioDeviceID dev = devices[i];
            UInt32 transport=0, alive=0;
            CFStringRef name=NULL;
            AudioStreamID streams[64];
            readProperty(dev,kAudioDevicePropertyTransportType,kAudioObjectPropertyScopeGlobal,&transport,sizeof transport);
            if (transport != kAudioDeviceTransportTypeBluetooth && transport != kAudioDeviceTransportTypeBluetoothLE) continue;
            readProperty(dev,kAudioDevicePropertyDeviceIsAlive,kAudioObjectPropertyScopeGlobal,&alive,sizeof alive);
            if (!alive || !readProperty(dev,kAudioDevicePropertyStreams,kAudioDevicePropertyScopeOutput,streams,sizeof streams)) continue;
            if (readProperty(dev,kAudioDevicePropertyDeviceUID,kAudioObjectPropertyScopeGlobal,&name,sizeof name) && name) {
                if ([(__bridge NSString *)name caseInsensitiveCompare:uid] == NSOrderedSame) {
                    found = dev;
                    matches++;
                }
                CFRelease(name);
            }
        }
        return matches == 1 ? found : 0;
    }
}


int connected(void) { return speakerOutput() != 0; }

void registerControls(void) {
    @autoreleasepool {
        MPRemoteCommandCenter *center = MPRemoteCommandCenter.sharedCommandCenter;
        for (MPRemoteCommand *cmd in @[center.togglePlayPauseCommand, center.pauseCommand,
                                       center.stopCommand, center.playCommand]) {
            cmd.enabled = YES;
            [cmd addTargetWithHandler:^MPRemoteCommandHandlerStatus(MPRemoteCommandEvent *event) {
                // The device-specific AVRCP monitor alone changes playback.
                return MPRemoteCommandHandlerStatusSuccess;
            }];
        }
        MPNowPlayingInfoCenter *info = MPNowPlayingInfoCenter.defaultCenter;
        info.nowPlayingInfo = @{MPMediaItemPropertyTitle:@"KALLSUP – Rauschen",
                                MPNowPlayingInfoPropertyPlaybackRate:@1.0,
                                MPNowPlayingInfoPropertyIsLiveStream:@YES};
        info.playbackState = MPNowPlayingPlaybackStatePlaying;
    }
}
void pumpControls(void) {
    @autoreleasepool {
        CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.01,false);

    }
}
