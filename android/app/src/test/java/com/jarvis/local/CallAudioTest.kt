package com.jarvis.local

import android.media.AudioDeviceInfo.TYPE_BLUETOOTH_SCO
import android.media.AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
import android.media.AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
import android.media.AudioDeviceInfo.TYPE_WIRED_HEADSET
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
}
