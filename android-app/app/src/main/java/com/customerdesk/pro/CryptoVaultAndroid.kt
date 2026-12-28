package com.customerdesk.pro

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Hardware-backed AndroidKeyStore AES-256-GCM local encryption helper (API 26+).
 * Protects cached tokens, customer metadata, and offline vault documents at rest.
 */
object CryptoVaultAndroid {

    private const val KEYSTORE_PROVIDER = "AndroidKeyStore"
    private const val KEY_ALIAS = "cdp_android_master_aes256_v1"
    private const val TRANSFORMATION = "AES/GCM/NoPadding"
    private const val GCM_IV_LEN = 12
    private const val GCM_TAG_BITS = 128
    private val MAGIC = byteArrayOf(0x43, 0x44, 0x50, 0x41, 0x32) // "CDPA2"
    private const val TEXT_PREFIX = "enc:CDPA2:"

    @Synchronized
    private fun getOrCreateKey(): SecretKey {
        val ks = KeyStore.getInstance(KEYSTORE_PROVIDER).apply { load(null) }
        val existing = ks.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing

        val kg = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE_PROVIDER)
        val spec = KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
        )
            .setKeySize(256)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setRandomizedEncryptionRequired(true)
            .build()
        kg.init(spec)
        return kg.generateKey()
    }

    fun encryptBytes(plain: ByteArray, aad: ByteArray = ByteArray(0)): ByteArray {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        if (aad.isNotEmpty()) cipher.updateAAD(aad)
        val iv = cipher.iv
        val ct = cipher.doFinal(plain)
        val out = ByteArray(MAGIC.size + 1 + iv.size + ct.size)
        System.arraycopy(MAGIC, 0, out, 0, MAGIC.size)
        out[MAGIC.size] = iv.size.toByte()
        System.arraycopy(iv, 0, out, MAGIC.size + 1, iv.size)
        System.arraycopy(ct, 0, out, MAGIC.size + 1 + iv.size, ct.size)
        return out
    }

    fun decryptBytes(blob: ByteArray, aad: ByteArray = ByteArray(0)): ByteArray? {
        if (blob.size < MAGIC.size || !blob.sliceArray(0 until MAGIC.size).contentEquals(MAGIC)) {
            // Backward compatible with legacy unencrypted cache files
            return blob
        }
        return try {
            val ivLen = blob[MAGIC.size].toInt() and 0xFF
            if (ivLen != GCM_IV_LEN || blob.size < MAGIC.size + 1 + ivLen + 16) return null
            val iv = blob.copyOfRange(MAGIC.size + 1, MAGIC.size + 1 + ivLen)
            val ct = blob.copyOfRange(MAGIC.size + 1 + ivLen, blob.size)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(GCM_TAG_BITS, iv))
            if (aad.isNotEmpty()) cipher.updateAAD(aad)
            cipher.doFinal(ct)
        } catch (_: Exception) {
            null
        }
    }

    fun encryptText(plain: String, context: String = "prefs"): String {
        if (plain.isEmpty()) return ""
        return try {
            val enc = encryptBytes(plain.toByteArray(Charsets.UTF_8), context.toByteArray(Charsets.UTF_8))
            TEXT_PREFIX + Base64.encodeToString(enc, Base64.NO_WRAP)
        } catch (_: Exception) {
            plain
        }
    }

    fun decryptText(raw: String?, context: String = "prefs"): String? {
        if (raw == null) return null
        if (!raw.startsWith(TEXT_PREFIX)) return raw
        return try {
            val blob = Base64.decode(raw.substring(TEXT_PREFIX.length), Base64.NO_WRAP)
            decryptBytes(blob, context.toByteArray(Charsets.UTF_8))?.toString(Charsets.UTF_8)
        } catch (_: Exception) {
            null
        }
    }
}
