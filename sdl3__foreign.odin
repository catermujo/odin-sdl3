package sdl3

VIRTUAL_JOYSTICK :: #config(SDL3_VIRTUAL_JOYSTICK, false)
MIXER :: #config(SDL3_MIXER, false)
when ODIN_ARCH == .wasm32 || ODIN_ARCH == .wasm64p32 {
    when VIRTUAL_JOYSTICK {
        #panic("SDL3_VIRTUAL_JOYSTICK is only available with native shared SDL")
    } else {
        @(export)
        foreign import lib "SDL3.wasm.a"
    }
    SYSTEM_SUPPORT :: false
} else {
    SYSTEM_SUPPORT :: ODIN_OS != .Windows && !ODIN_PLATFORM_SUBTARGET_IOS && ODIN_PLATFORM_SUBTARGET != .Android && (ODIN_OS != .Darwin || !MIXER)
    LINK :: #config(SDL3_LINK, "system" when SYSTEM_SUPPORT else "static" when ODIN_PLATFORM_SUBTARGET_IOS else "shared")

    when VIRTUAL_JOYSTICK && LINK != "shared" {
        #panic("SDL3_VIRTUAL_JOYSTICK requires shared SDL linkage")
    }

    when ODIN_OS == .Darwin && MIXER && LINK == "system" {
        #panic("not available on brew yet, you gotta copile")
    }

    when ODIN_OS == .Windows {
        when ODIN_ARCH == .amd64 {
            when LINK == "shared" {
                when VIRTUAL_JOYSTICK {
                    @(export)
                    foreign import lib "windows_x64/virtual/SDL3.lib"
                } else {
                    @(export)
                    foreign import lib "windows_x64/SDL3.lib"
                }
            } else when LINK == "static" {
                @(require) foreign import "system:Kernel32.lib"
                @(require) foreign import "system:User32.lib"
                @(require) foreign import "system:Gdi32.lib"
                @(require) foreign import "system:Winmm.lib"
                @(require) foreign import "system:Imm32.lib"
                @(require) foreign import "system:Ole32.lib"
                @(require) foreign import "system:Oleaut32.lib"
                @(require) foreign import "system:Version.lib"
                @(require) foreign import "system:Uuid.lib"
                @(require) foreign import "system:Advapi32.lib"
                @(require) foreign import "system:Setupapi.lib"
                @(require) foreign import "system:Shell32.lib"
                @(require) foreign import "system:Cfgmgr32.lib"
                @(export)
                foreign import lib "windows_x64/SDL3_static.lib"
            }
        } else when ODIN_ARCH == .arm64 {
            when LINK == "shared" {
                when VIRTUAL_JOYSTICK {
                    @(export)
                    foreign import lib "windows_arm64/virtual/SDL3.lib"
                } else {
                    @(export)
                    foreign import lib "windows_arm64/SDL3.lib"
                }
            } else when LINK == "static" {
                @(require) foreign import "system:Kernel32.lib"
                @(require) foreign import "system:User32.lib"
                @(require) foreign import "system:Gdi32.lib"
                @(require) foreign import "system:Winmm.lib"
                @(require) foreign import "system:Imm32.lib"
                @(require) foreign import "system:Ole32.lib"
                @(require) foreign import "system:Oleaut32.lib"
                @(require) foreign import "system:Version.lib"
                @(require) foreign import "system:Uuid.lib"
                @(require) foreign import "system:Advapi32.lib"
                @(require) foreign import "system:Setupapi.lib"
                @(require) foreign import "system:Shell32.lib"
                @(require) foreign import "system:Cfgmgr32.lib"
                @(export)
                foreign import lib "windows_arm64/SDL3_static.lib"
            }
        } else {
            #panic("vendor/sdl supports windows amd64/arm64 only")
        }
    } else when ODIN_OS == .Darwin && ODIN_PLATFORM_SUBTARGET_IOS {
        when ODIN_ARCH == .arm64 && (ODIN_PLATFORM_SUBTARGET == .iPhoneSimulator || ODIN_PLATFORM_SUBTARGET == .iPhone) {
            @(require) foreign import "system:System"
            @(require) foreign import "system:ObjC"
            @(require) foreign import "system:iconv"
            @(require) foreign import "system:AVFoundation.framework"
            @(require) foreign import "system:Foundation.framework"
            @(require) foreign import "system:UIKit.framework"
            @(require) foreign import "system:CoreFoundation.framework"
            @(require) foreign import "system:CoreAudio.framework"
            @(require) foreign import "system:CoreMedia.framework"
            @(require) foreign import "system:UniformTypeIdentifiers.framework"
            @(require) foreign import "system:CoreGraphics.framework"
            @(require) foreign import "system:CoreVideo.framework"
            @(require) foreign import "system:CoreMotion.framework"
            @(require) foreign import "system:CoreHaptics.framework"
            @(require) foreign import "system:CoreBluetooth.framework"
            @(require) foreign import "system:AudioToolbox.framework"
            @(require) foreign import "system:QuartzCore.framework"
            @(require) foreign import "system:GameController.framework"
            @(require) foreign import "system:Metal.framework"
            @(require) foreign import "system:OpenGLES.framework"
            when ODIN_PLATFORM_SUBTARGET == .iPhoneSimulator {
                @(export)
                foreign import lib "iossim_arm64/SDL3.iossim.a"
            } else {
                @(export)
                foreign import lib "ios_arm64/SDL3.ios.a"
            }
        } else {
            #panic("vendor/sdl iOS support currently provides arm64 iphone/iphonesimulator only")
        }
    } else when ODIN_PLATFORM_SUBTARGET == .Android {
        when ODIN_ARCH == .arm64 {
            @(export)
            foreign import lib "android_arm64/libSDL3.so"
        } else {
            #panic("vendor/sdl Android support currently provides arm64 only")
        }
    } else when ODIN_OS == .Darwin {
        when ODIN_ARCH == .amd64 {
            when LINK == "static" {
                @(require) foreign import "system:System"
                @(require) foreign import "system:ObjC"
                @(require) foreign import "system:iconv"
                @(require) foreign import "system:AVFoundation.framework"
                @(require) foreign import "system:Foundation.framework"
                @(require) foreign import "system:CoreFoundation.framework"
                @(require) foreign import "system:CoreAudio.framework"
                @(require) foreign import "system:CoreMedia.framework"
                @(require) foreign import "system:UniformTypeIdentifiers.framework"
                @(require) foreign import "system:CoreGraphics.framework"
                @(require) foreign import "system:CoreVideo.framework"
                @(require) foreign import "system:CoreServices.framework"
                @(require) foreign import "system:CoreHaptics.framework"
                @(require) foreign import "system:AudioToolbox.framework"
                @(require) foreign import "system:IOKit.framework"
                @(require) foreign import "system:QuartzCore.framework"
                @(require) foreign import "system:GameController.framework"
                @(require) foreign import "system:ForceFeedback.framework"
                @(require) foreign import "system:Metal.framework"
                @(require) foreign import "system:MetalKit.framework"
                @(require) foreign import "system:Cocoa.framework"
                @(require) foreign import "system:AppKit.framework"
                @(require) foreign import "system:Carbon.framework"
                @(export)
                foreign import lib "darwin_x64/SDL3.darwin.a"
            } else when LINK == "shared" {
                when VIRTUAL_JOYSTICK {
                    @(export)
                    foreign import lib "darwin_x64/virtual/libSDL3.0.dylib"
                } else {
                    // Pin Darwin shared import to ABI-major install-name so vendor tree does not need duplicate unversioned alias files.
                    @(export)
                    foreign import lib "darwin_x64/libSDL3.0.dylib"
                }
            } else {
                @(export)
                foreign import lib "system:SDL3"
            }
        } else when ODIN_ARCH == .arm64 {
            when LINK == "static" {
                @(require) foreign import "system:System"
                @(require) foreign import "system:ObjC"
                @(require) foreign import "system:iconv"
                @(require) foreign import "system:AVFoundation.framework"
                @(require) foreign import "system:Foundation.framework"
                @(require) foreign import "system:CoreFoundation.framework"
                @(require) foreign import "system:CoreAudio.framework"
                @(require) foreign import "system:CoreMedia.framework"
                @(require) foreign import "system:UniformTypeIdentifiers.framework"
                @(require) foreign import "system:CoreGraphics.framework"
                @(require) foreign import "system:CoreVideo.framework"
                @(require) foreign import "system:CoreServices.framework"
                @(require) foreign import "system:CoreHaptics.framework"
                @(require) foreign import "system:AudioToolbox.framework"
                @(require) foreign import "system:IOKit.framework"
                @(require) foreign import "system:QuartzCore.framework"
                @(require) foreign import "system:GameController.framework"
                @(require) foreign import "system:ForceFeedback.framework"
                @(require) foreign import "system:Metal.framework"
                @(require) foreign import "system:MetalKit.framework"
                @(require) foreign import "system:Cocoa.framework"
                @(require) foreign import "system:AppKit.framework"
                @(require) foreign import "system:Carbon.framework"
                @(export)
                foreign import lib "darwin_arm64/SDL3.darwin.a"
            } else when LINK == "shared" {
                when VIRTUAL_JOYSTICK {
                    @(export)
                    foreign import lib "darwin_arm64/virtual/libSDL3.0.dylib"
                } else {
                    // Pin Darwin shared import to ABI-major install-name so vendor tree does not need duplicate unversioned alias files.
                    @(export)
                    foreign import lib "darwin_arm64/libSDL3.0.dylib"
                }
            } else {
                @(export)
                foreign import lib "system:SDL3"
            }
        } else {
            #panic("vendor/sdl supports Darwin amd64/arm64 only")
        }
    } else when ODIN_OS == .Linux {
        when LINK == "static" {
            @(require) foreign import "system:EGL"
            when ODIN_ARCH == .amd64 {
                @(export)
                foreign import lib "linux_x64/SDL3.linux.a"
            } else when ODIN_ARCH == .arm64 {
                @(export)
                foreign import lib "linux_arm64/SDL3.linux.a"
            } else {
                #panic("vendor/sdl static link supports only linux amd64/arm64")
            }
        } else when LINK == "shared" {
            when ODIN_ARCH == .amd64 {
                when VIRTUAL_JOYSTICK {
                    @(export)
                    foreign import lib "linux_x64/virtual/libSDL3.so"
                } else {
                    @(export)
                    foreign import lib "linux_x64/libSDL3.so"
                }
            } else when ODIN_ARCH == .arm64 {
                when VIRTUAL_JOYSTICK {
                    @(export)
                    foreign import lib "linux_arm64/virtual/libSDL3.so"
                } else {
                    @(export)
                    foreign import lib "linux_arm64/libSDL3.so"
                }
            } else {
                #panic("vendor/sdl shared link supports only linux amd64/arm64")
            }
        } else {
            @(export)
            foreign import lib "system:SDL3"
        }
    }
}
