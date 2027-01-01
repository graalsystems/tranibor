package systems.graal.tranibor.phone

import org.junit.Assert.assertEquals
import org.junit.Test

class NotificationsTest {
    @Test
    fun somethingNewIsWhatWaitsMoreThanBeforeOnAScreen() {
        val before = mapOf("today" to 1, "due" to 3)
        assertEquals(0, Waiting.more(before, mapOf("today" to 1, "due" to 2)))
        assertEquals(1, Waiting.more(before, mapOf("today" to 2, "due" to 2)))
        assertEquals(2, Waiting.more(before, mapOf("today" to 1, "due" to 3, "new" to 2)))
        // The first look says nothing: there is nothing to compare with.
        assertEquals(0, Waiting.more(null, mapOf("today" to 4)))
    }

    @Test
    fun aPushedNoticeIsReadAsTheWebsWorkerReadsIt() {
        val notice = Notice.read("""{"title":"North","line":"1 waits","url":"/a/acme/north/s","ref":{"kind":"app","id":"x"}}""".toByteArray())
        assertEquals(Notice("North", "1 waits", "/a/acme/north/s", "app:x"), notice)
        assertEquals(Notice("", "", "", "app:"), Notice.read("junk".toByteArray()))
    }

    @Test
    fun aNoticeOpensAPageOfItsOwnAppOnly() {
        val s = session()
        assertEquals("/a/acme/north/s/due", Notice.pathFor(s, "/a/acme/north/s/due"))
        assertEquals("/a/acme/north/s", Notice.pathFor(s, "${s.origin}/a/acme/north/s"))
        for (url in listOf("", "https://evil.test/a/acme/north/s", "/a/acme/south/s", "/a/acme/northern/s", "/me", "//evil.test/x")) {
            assertEquals(url, "/a/acme/north", Notice.pathFor(s, url))
        }
    }
}
