package systems.graal.tranibor.phone.filter

import java.text.Normalizer

/** Why a message or a call stays on the phone. */
enum class Stays { NOT_A_NUMBER, CODE, NEVER }

/**
 * What never leaves the phone (ADR 0394 point 3): a sender that is no telephone number (banks, deliveries and
 * codes write as a name or a short number), a text that holds a one-time code, and the numbers of the person's
 * own list. No Android in here: the rule is read and tested by itself. It is a rule of thumb, and `corpus.txt`
 * of the tests says what it gets wrong.
 */
object Filter {
    /** [number] is [sender] written internationally, when that could be done: the list is matched on both. */
    fun whyItStays(sender: String, text: String?, never: Collection<String>, number: String? = null): Stays? = when {
        !isNumber(sender) -> Stays.NOT_A_NUMBER
        never.any { same(it, sender) || (number != null && same(it, number)) } -> Stays.NEVER
        text != null && holdsCode(text) -> Stays.CODE
        else -> null
    }

    private val NUMBER = Regex("\\+?[0-9]{7,15}")
    private val BETWEEN = Regex("[ \\u00A0\\u202F.\\-/()]")

    fun isNumber(sender: String): Boolean = NUMBER.matches(sender.replace(BETWEEN, ""))

    /**
     * Whether two writings are of one number: the last nine digits, which the national and the international
     * forms share. It errs towards keeping on the phone.
     */
    fun same(one: String, other: String): Boolean {
        val a = one.filter(Char::isDigit).takeLast(SIGNIFICANT)
        val b = other.filter(Char::isDigit).takeLast(SIGNIFICANT)
        return a.isNotEmpty() && a == b
    }

    private const val SIGNIFICANT = 9

    /** How far, in characters, a word of the list may be from the digits it names. */
    private const val NEAR = 50

    private val WORDS = Regex(
        "\\b(" +
            listOf(
                "codes?", "otp", "pin", "mdp", "passcode", "password", "mot de passe",
                "verification", "verify", "verifier", "authentication", "authentification", "validation",
                "2fa", "3-?d ?secure", "one[- ]time", "usage unique",
                "log ?in", "sign[- ]in", "connexion", "identifiant",
            ).joinToString("|") +
            ")\\b",
    )

    /** A postal code is no secret. */
    private val POSTAL = Regex("\\b(code postal|post ?code|zip ?code)\\b")

    /** Four to eight digits in one piece, or in two halves (`123 456`, `1234-5678`). */
    private val DIGITS = Regex(
        "(?<![0-9])[0-9]{4,8}(?![0-9])" +
            "|(?<![0-9])[0-9]{3}[ \\u00A0-][0-9]{3}(?![0-9])" +
            "|(?<![0-9])[0-9]{4}[ \\u00A0-][0-9]{4}(?![0-9])",
    )

    private val LETTER_DASH = Regex("\\b[A-Z]-[0-9]{6}\\b")
    private val MARKS = Regex("\\p{Mn}+")

    fun holdsCode(text: String): Boolean {
        if (LETTER_DASH.containsMatchIn(text)) return true
        val plain = POSTAL.replace(
            MARKS.replace(Normalizer.normalize(text, Normalizer.Form.NFD), "").lowercase(),
            "postal",
        )
        val words = WORDS.findAll(plain).map { it.range }.toList()
        if (words.isEmpty()) return false
        return DIGITS.findAll(plain).any { digits ->
            words.any { word -> maxOf(digits.range.first - word.last, word.first - digits.range.last) <= NEAR }
        }
    }
}
