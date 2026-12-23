#import <IOBluetooth/IOBluetooth.h>
#import <Foundation/Foundation.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        BOOL battery = argc == 3 && !strcmp(argv[2], "--battery");
        BOOL signal = argc == 3 && !strcmp(argv[2], "--rssi");
        if (!battery && !signal && argc != 2) return 2;
        IOBluetoothDevice *speaker = [IOBluetoothDevice deviceWithAddressString:
            [NSString stringWithUTF8String:argv[1]]];
        if (!speaker || !speaker.isPaired || ![speaker.name isEqualToString:NSProcessInfo.processInfo.environment[@"KALLSUP_NAME"]]) {
            fprintf(stderr, "KALLSUP: Kopplung nicht gefunden.\n");
            return 3;
        }
        if (signal) {
            if (!speaker.isConnected) return 5;
            printf("%d\n", (int)speaker.rawRSSI);
            return 0;
        }
        if (battery) {
            // Optional macOS property. Zero also means "no reading".
            NSString *key = @"batteryPercentSingle";
            if (!speaker.isConnected || ![speaker respondsToSelector:NSSelectorFromString(key)]) return 5;
            NSNumber *level = [speaker valueForKey:key];
            if (level.intValue < 1 || level.intValue > 100) return 6;
            printf("%d\n", level.intValue);
            return 0;
        }
        if (speaker.isConnected) return 0;
        IOReturn result = [speaker openConnection];
        if (result != kIOReturnSuccess && !speaker.isConnected) {
            fprintf(stderr, "KALLSUP: Bluetooth-Verbindung fehlgeschlagen (%x)\n", result);
            return 4;
        }
        return 0;
    }
}
