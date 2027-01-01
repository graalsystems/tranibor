package systems.graal.tranibor.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AppAddressTest {
    private val token = "abcDEF0123456789abcDEF0123456789" // gitleaks:allow

    @Test
    fun anInvitationGivesTheInstanceTheAppAndTheToken() {
        val read = AppAddress.parse("  https://Apps.Example.com/a/acme/north/join#$token \n")!!
        assertEquals(AppAddress("https://apps.example.com", "acme", "north", "/a/acme/north/join", token), read)
    }

    @Test
    fun anAddressOfAnAppWithoutTokenOpensItsPage() {
        val read = AppAddress.parse("https://apps.example.com:8443/a/acme/north/s/today")!!
        assertEquals("https://apps.example.com:8443", read.origin)
        assertEquals("/a/acme/north/s/today", read.path)
        assertNull(read.token)
    }

    @Test
    fun whatIsNotAnAppAddressIsRefused() {
        for (text in listOf(
            "", "hello", "apps.example.com/a/acme/north", "http://apps.example.com/a/acme/north",
            "https://user@apps.example.com/a/acme/north", "https://apps.example.com/a/acme",
            "https://apps.example.com/x/acme/north", "https://apps.example.com/a/acme/..",
            "https://apps.example.com/a/acme/no%3Brth", "https://apps.example.com/a/acme/north/join#short",
            "intent://apps.example.com/a/acme/north", "file:///a/acme/north",
        )) {
            assertNull(text, AppAddress.parse(text))
        }
    }

    @Test
    fun aFragmentIsATokenOnTheJoinPageOnly() {
        assertNull(AppAddress.parse("https://apps.example.com/a/acme/north/s#$token")!!.token)
    }
}
