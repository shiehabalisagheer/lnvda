#ifndef LINDA_HMAC_H
#define LINDA_HMAC_H

/* SHA-256 and HMAC-SHA-256 (FIPS 180-4, RFC 2104) for the bridge's handshake, which proves that each
 * side holds the descriptor's token without either side sending it. */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define LINDA_SHA256_BYTES 32u
/* A handshake nonce: 32 random bytes, sent as 64 lowercase hexadecimal digits. */
#define LINDA_NONCE_BYTES 32u
#define LINDA_HEX_CHARS (2u * LINDA_SHA256_BYTES)

void linda_sha256(const uint8_t *data, size_t len, uint8_t out[LINDA_SHA256_BYTES]);

void linda_hmac_sha256(
	const uint8_t *key,
	size_t key_len,
	const uint8_t *msg,
	size_t msg_len,
	uint8_t out[LINDA_SHA256_BYTES]
);

/* Writes 2 * len lowercase hexadecimal digits and a terminating NUL. */
void linda_hex(const uint8_t *data, size_t len, char *out);

/* Whether s is exactly LINDA_HEX_CHARS lowercase hexadecimal digits. */
bool linda_is_hex64(const char *s, size_t len);

/* Compares two equal-length buffers in time that does not depend on where they differ. */
bool linda_equal_ct(const void *a, const void *b, size_t len);

/* Fills buf with random bytes from the system's generator. */
bool linda_random_bytes(void *buf, size_t len);

/* The handshake's proof that the token's holder saw both nonces, as hexadecimal:
 * HMAC-SHA-256(token, "linda-wine-" role "\n" first "\n" second). The server proves itself with
 * role "server", first the bridge's nonce; the bridge answers with role "bridge", first the
 * server's. */
bool linda_handshake_proof(
	const char *token,
	const char *role,
	const char *first,
	const char *second,
	char out[LINDA_HEX_CHARS + 1]
);

#ifdef __cplusplus
}
#endif

#endif
