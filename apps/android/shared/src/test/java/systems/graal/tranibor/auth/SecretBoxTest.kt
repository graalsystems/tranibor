package systems.graal.tranibor.auth

import java.security.AlgorithmParameters
import java.security.InvalidAlgorithmParameterException
import java.security.Key
import java.security.Provider
import java.security.SecureRandom
import java.security.spec.AlgorithmParameterSpec
import javax.crypto.Cipher
import javax.crypto.CipherSpi
import javax.crypto.spec.SecretKeySpec
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class SecretBoxTest {
    @Test fun `a sealed secret opens to what was sealed and is not readable as it is`() {
        val box = AesGcmBox.inMemory()
        val sealed = box.seal("chs_token".encodeToByteArray())
        assertFalse(sealed.decodeToString().contains("chs_token"))
        assertArrayEquals("chs_token".encodeToByteArray(), box.open(sealed))
    }

    @Test fun `two seals of the same secret differ`() {
        val box = AesGcmBox.inMemory()
        assertFalse(box.seal(byteArrayOf(1, 2, 3)).contentEquals(box.seal(byteArrayOf(1, 2, 3))))
    }

    /** The Android Keystore's AES-GCM, as far as sealing goes: it draws the IV itself and refuses one from the caller. */
    private class KeystoreLikeGcm : CipherSpi() {
        private val inner: Cipher = Cipher.getInstance(AesGcmBox.TRANSFORM)
        override fun engineSetMode(mode: String?) = Unit
        override fun engineSetPadding(padding: String?) = Unit
        override fun engineGetBlockSize() = 16
        override fun engineGetOutputSize(inputLen: Int) = inner.getOutputSize(inputLen)
        override fun engineGetIV(): ByteArray? = inner.iv
        override fun engineGetParameters(): AlgorithmParameters? = inner.parameters
        override fun engineInit(opmode: Int, key: Key, random: SecureRandom?) = inner.init(opmode, key)
        override fun engineInit(opmode: Int, key: Key, params: AlgorithmParameterSpec?, random: SecureRandom?) {
            if (opmode == Cipher.ENCRYPT_MODE && params != null) throw InvalidAlgorithmParameterException("Caller-provided IV not permitted")
            inner.init(opmode, key, params)
        }
        override fun engineInit(opmode: Int, key: Key, params: AlgorithmParameters?, random: SecureRandom?) = inner.init(opmode, key, params)
        override fun engineUpdate(input: ByteArray, offset: Int, len: Int): ByteArray? = inner.update(input, offset, len)
        override fun engineUpdate(input: ByteArray, offset: Int, len: Int, output: ByteArray, outOffset: Int) =
            inner.update(input, offset, len, output, outOffset)
        override fun engineDoFinal(input: ByteArray?, offset: Int, len: Int): ByteArray = inner.doFinal(input, offset, len)
        override fun engineDoFinal(input: ByteArray?, offset: Int, len: Int, output: ByteArray, outOffset: Int) =
            inner.doFinal(input, offset, len, output, outOffset)
    }

    @Suppress("DEPRECATION") // the android.jar Provider has only the (String, double, String) constructor
    private object TestProvider : Provider("keystore-like", 1.0, "refuses a caller's IV")

    private fun keystoreLike(): Cipher = object : Cipher(KeystoreLikeGcm(), TestProvider, AesGcmBox.TRANSFORM) {}

    @Test fun `a key that refuses a caller's IV, as the Android Keystore does, still seals and opens`() {
        val key = SecretKeySpec(ByteArray(32) { 3 }, "AES")
        val box = AesGcmBox({ key }, cipher = ::keystoreLike)
        val sealed = box.seal("chs_token".encodeToByteArray())
        assertEquals(AesGcmBox.IV_BYTES + "chs_token".length + AesGcmBox.TAG_BITS / 8, sealed.size)
        assertArrayEquals("chs_token".encodeToByteArray(), box.open(sealed))
        assertFalse(sealed.contentEquals(box.seal("chs_token".encodeToByteArray())))
    }

    @Test fun `a blob tampered with, or sealed by another key, does not open`() {
        val sealed = AesGcmBox.inMemory().seal(byteArrayOf(1, 2, 3))
        assertNull(AesGcmBox.inMemory(ByteArray(32) { 9 }).open(sealed))
        sealed[sealed.size - 1] = (sealed.last() + 1).toByte()
        assertNull(AesGcmBox.inMemory().open(sealed))
    }
}
