package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TypedKeysTest {
    @Test fun lettersDigitsAndShift() {
        assertEquals("a", typed(4, false))
        assertEquals("Z", typed(29, true))
        assertEquals("1", typed(30, false))
        assertEquals("@", typed(31, true))
        assertEquals("0", typed(39, false))
    }

    @Test fun punctuationOnAUsLayout() {
        val plain = (45..56).joinToString("") { typed(it, false)!! }
        val shifted = (45..56).joinToString("") { typed(it, true)!! }
        assertEquals("-=[]\\#;'`,./", plain)
        assertEquals("_+{}|~:\"~<>?", shifted)
        assertEquals(" ", typed(44, false))
    }

    @Test fun keypad() {
        assertEquals("7", typed(95, false))
        assertEquals("+", typed(87, false))
        assertEquals(".", typed(99, false))
    }

    @Test fun keysWithoutText() {
        for (usage in listOf(40, 41, 42, 58, 76, 79, 224)) assertNull(typed(usage, false))
    }
}
