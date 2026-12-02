package com.jarvis.local

import android.media.AudioDeviceInfo.TYPE_BLUETOOTH_SCO
import android.media.AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
import android.media.AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
import android.media.AudioDeviceInfo.TYPE_WIRED_HEADSET
import android.media.AudioDeviceInfo.TYPE_WIRED_HEADPHONES
import android.media.AudioDeviceInfo.TYPE_BLUETOOTH_A2DP
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CallAudioTest {
    @Test fun earpieceByDefaultLikeAPhoneCall() {
        assertEquals(TYPE_BUILTIN_EARPIECE,
            CallAudio.pick(CallAudio.Route.EARPIECE, listOf(TYPE_BUILTIN_SPEAKER, TYPE_BUILTIN_EARPIECE)))
    }

    @Test fun aConnectedHeadsetWinsOverTheEarpiece() {
        assertEquals(TYPE_BLUETOOTH_SCO, CallAudio.pick(CallAudio.Route.EARPIECE,
            listOf(TYPE_BUILTIN_EARPIECE, TYPE_BUILTIN_SPEAKER, TYPE_BLUETOOTH_SCO)))
        assertEquals(TYPE_WIRED_HEADSET, CallAudio.pick(CallAudio.Route.EARPIECE,
            listOf(TYPE_WIRED_HEADSET, TYPE_BUILTIN_EARPIECE)))
    }

    @Test fun speakerWhenAskedEvenWithAHeadset() {
        assertEquals(TYPE_BUILTIN_SPEAKER, CallAudio.pick(CallAudio.Route.SPEAKER,
            listOf(TYPE_BLUETOOTH_SCO, TYPE_BUILTIN_EARPIECE, TYPE_BUILTIN_SPEAKER)))
    }

    @Test fun nothingSuitableLeavesTheDefault() {
        assertNull(CallAudio.pick(CallAudio.Route.EARPIECE, listOf(TYPE_BUILTIN_SPEAKER)))
        assertNull(CallAudio.pick(CallAudio.Route.SPEAKER, emptyList()))
    }

    @Test fun aHeadsetWithAMicrophoneComesFirst() {
        // Bluetooth glasses/earbuds (call profile) carry the microphone even with wired headphones plugged in.
        assertEquals(TYPE_BLUETOOTH_SCO, CallAudio.pick(CallAudio.Route.EARPIECE,
            listOf(TYPE_WIRED_HEADPHONES, TYPE_BUILTIN_EARPIECE, TYPE_BLUETOOTH_SCO)))
        assertEquals(TYPE_WIRED_HEADSET, CallAudio.pick(CallAudio.Route.EARPIECE,
            listOf(TYPE_WIRED_HEADPHONES, TYPE_WIRED_HEADSET)))
    }

    @Test fun mediaOnlyBluetoothIsNotACallDevice() {
        // A2DP has no microphone: the call stays on the earpiece until the headset's call profile is there.
        assertEquals(TYPE_BUILTIN_EARPIECE, CallAudio.pick(CallAudio.Route.EARPIECE,
            listOf(TYPE_BLUETOOTH_A2DP, TYPE_BUILTIN_EARPIECE)))
    }
}
