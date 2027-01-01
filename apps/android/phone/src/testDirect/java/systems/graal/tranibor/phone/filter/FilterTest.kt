package systems.graal.tranibor.phone.filter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The filter on the corpus written for it (`corpus.txt`), and on the forms a number and a code take. */
class FilterTest {
    private data class Line(val group: String, val sender: String, val does: String, val wanted: String, val text: String)

    private val corpus: List<Line> = checkNotNull(javaClass.getResourceAsStream("/corpus.txt"))
        .bufferedReader().readLines()
        .filter { it.isNotBlank() && !it.startsWith("#") }
        .map { it.split('|').let { (g, s, d, w, t) -> Line(g, s, d, w, t) } }

    private fun judged(line: Line) = when (Filter.whyItStays(line.sender, line.text, emptyList())) {
        null -> "send"
        Stays.NOT_A_NUMBER -> "number"
        Stays.CODE -> "code"
        Stays.NEVER -> "never"
    }

    @Test
    fun everyMessageOfTheCorpusIsJudgedAsWritten() {
        assertEquals(200, corpus.size)
        val wrong = corpus.filter { judged(it) != it.does }.map { "${judged(it)}, not ${it.does}: ${it.sender} ${it.text}" }
        assertEquals(emptyList<String>(), wrong)
    }

    /**
     * What the rule gets wrong, counted: the corpus marks each with what its owner would want. A false refusal
     * keeps on the phone what could have been sent; a false pass sends what should have stayed.
     */
    @Test
    fun whatTheRuleGetsWrongIsKnown() {
        val falseRefusals = corpus.filter { it.wanted == "send" }
        val falsePasses = corpus.filter { it.wanted == "code" }
        assertTrue(falseRefusals.all { it.does == "code" } && falsePasses.all { it.does == "send" })
        // Door, gate, alarm and wifi codes a customer gives, error codes of an appliance, a client code.
        assertEquals(FALSE_REFUSALS, falseRefusals.size)
        // A code with no word of the list near it, one in letters or in words, one in a link's address.
        assertEquals(FALSE_PASSES, falsePasses.size)
    }

    @Test
    fun aSenderIsATelephoneNumberOfSevenToFifteenDigits() {
        for (yes in listOf("+33612345678", "06 12 34 56 78", "(415) 555-0132", "555.0132", "1234567", "+123456789012345")) {
            assertTrue(yes, Filter.isNumber(yes))
        }
        for (no in listOf("", "BNPPARIBAS", "38000", "123456", "+1234567890123456", "info@example.test", "06 12 34 AB", "+33+612345678")) {
            assertFalse(no, Filter.isNumber(no))
        }
    }

    @Test
    fun aCodeIsFourToEightDigitsNearAWordOrTheGPattern() {
        for (yes in listOf("code 4821", "Your OTP: 12345678", "code : 123 456", "1234-5678 is your passcode", "G-123456",
            "VÉRIFICATION 90210", "mot de passe 4471")) {
            assertTrue(yes, Filter.holdsCode(yes))
        }
        for (no in listOf("code 123", "code 123456789", "rappelez au 06 12 34 56 78", "1500 euros", "FA-2024118",
            "code postal 75011", "a code. " + "x".repeat(80) + " 4821", "codeine 4821")) {
            assertFalse(no, Filter.holdsCode(no))
        }
    }

    @Test
    fun aNumberOfTheListStaysHoweverItIsWritten() {
        val never = listOf("+33612345678")
        for (sender in listOf("+33612345678", "06 12 34 56 78", "0033612345678")) {
            assertEquals(sender, Stays.NEVER, Filter.whyItStays(sender, "bonjour", never))
        }
        assertEquals(Stays.NEVER, Filter.whyItStays("06 12 34 56 78", null, never, number = "+33612345678"))
        assertNull(Filter.whyItStays("+33612345679", "bonjour", never))
    }

    private companion object {
        const val FALSE_REFUSALS = 16
        const val FALSE_PASSES = 8
    }
}
