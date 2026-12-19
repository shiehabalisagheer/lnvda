#include "linda_hmac.h"

#include <windows.h>
#include <ntsecapi.h>

#include <stdlib.h>
#include <string.h>

typedef struct {
	uint32_t state[8];
	uint64_t length;
	uint8_t block[64];
	size_t used;
} sha256_ctx;

static const uint32_t K[64] = {
	0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
	0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
	0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
	0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
	0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
	0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
	0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
	0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u, 0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

static uint32_t rotr(uint32_t x, unsigned n) {
	return (x >> n) | (x << (32u - n));
}

static void sha256_compress(uint32_t state[8], const uint8_t block[64]) {
	uint32_t w[64];
	for (unsigned i = 0; i < 16; i++) {
		w[i] = ((uint32_t)block[4 * i] << 24) | ((uint32_t)block[4 * i + 1] << 16) |
		       ((uint32_t)block[4 * i + 2] << 8) | (uint32_t)block[4 * i + 3];
	}
	for (unsigned i = 16; i < 64; i++) {
		uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
		uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
		w[i] = w[i - 16] + s0 + w[i - 7] + s1;
	}
	uint32_t a = state[0], b = state[1], c = state[2], d = state[3];
	uint32_t e = state[4], f = state[5], g = state[6], h = state[7];
	for (unsigned i = 0; i < 64; i++) {
		uint32_t t1 = h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
		uint32_t t2 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
		h = g;
		g = f;
		f = e;
		e = d + t1;
		d = c;
		c = b;
		b = a;
		a = t1 + t2;
	}
	state[0] += a;
	state[1] += b;
	state[2] += c;
	state[3] += d;
	state[4] += e;
	state[5] += f;
	state[6] += g;
	state[7] += h;
}

static void sha256_init(sha256_ctx *ctx) {
	static const uint32_t initial[8] = {
		0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
		0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u,
	};
	memcpy(ctx->state, initial, sizeof(initial));
	ctx->length = 0;
	ctx->used = 0;
}

static void sha256_update(sha256_ctx *ctx, const uint8_t *data, size_t len) {
	ctx->length += (uint64_t)len;
	while (len > 0) {
		size_t take = 64 - ctx->used;
		if (take > len) {
			take = len;
		}
		memcpy(ctx->block + ctx->used, data, take);
		ctx->used += take;
		data += take;
		len -= take;
		if (ctx->used == 64) {
			sha256_compress(ctx->state, ctx->block);
			ctx->used = 0;
		}
	}
}

static void sha256_final(sha256_ctx *ctx, uint8_t out[LINDA_SHA256_BYTES]) {
	uint64_t bits = ctx->length * 8u;
	uint8_t pad = 0x80;
	sha256_update(ctx, &pad, 1);
	uint8_t zero = 0;
	while (ctx->used != 56) {
		sha256_update(ctx, &zero, 1);
	}
	uint8_t len_be[8];
	for (unsigned i = 0; i < 8; i++) {
		len_be[i] = (uint8_t)(bits >> (56 - 8 * i));
	}
	sha256_update(ctx, len_be, 8);
	for (unsigned i = 0; i < 8; i++) {
		out[4 * i] = (uint8_t)(ctx->state[i] >> 24);
		out[4 * i + 1] = (uint8_t)(ctx->state[i] >> 16);
		out[4 * i + 2] = (uint8_t)(ctx->state[i] >> 8);
		out[4 * i + 3] = (uint8_t)ctx->state[i];
	}
	SecureZeroMemory(ctx, sizeof(*ctx));
}

void linda_sha256(const uint8_t *data, size_t len, uint8_t out[LINDA_SHA256_BYTES]) {
	sha256_ctx ctx;
	sha256_init(&ctx);
	sha256_update(&ctx, data, len);
	sha256_final(&ctx, out);
}

void linda_hmac_sha256(
	const uint8_t *key,
	size_t key_len,
	const uint8_t *msg,
	size_t msg_len,
	uint8_t out[LINDA_SHA256_BYTES]
) {
	uint8_t key_block[64];
	memset(key_block, 0, sizeof(key_block));
	if (key_len > sizeof(key_block)) {
		linda_sha256(key, key_len, key_block);
	} else if (key_len > 0) {
		memcpy(key_block, key, key_len);
	}
	uint8_t pad[64];
	uint8_t inner[LINDA_SHA256_BYTES];
	sha256_ctx ctx;

	for (unsigned i = 0; i < 64; i++) {
		pad[i] = (uint8_t)(key_block[i] ^ 0x36u);
	}
	sha256_init(&ctx);
	sha256_update(&ctx, pad, sizeof(pad));
	sha256_update(&ctx, msg, msg_len);
	sha256_final(&ctx, inner);

	for (unsigned i = 0; i < 64; i++) {
		pad[i] = (uint8_t)(key_block[i] ^ 0x5cu);
	}
	sha256_init(&ctx);
	sha256_update(&ctx, pad, sizeof(pad));
	sha256_update(&ctx, inner, sizeof(inner));
	sha256_final(&ctx, out);

	SecureZeroMemory(key_block, sizeof(key_block));
	SecureZeroMemory(pad, sizeof(pad));
	SecureZeroMemory(inner, sizeof(inner));
}

void linda_hex(const uint8_t *data, size_t len, char *out) {
	static const char digits[] = "0123456789abcdef";
	for (size_t i = 0; i < len; i++) {
		out[2 * i] = digits[data[i] >> 4];
		out[2 * i + 1] = digits[data[i] & 0x0fu];
	}
	out[2 * len] = '\0';
}

bool linda_is_hex64(const char *s, size_t len) {
	if (!s || len != LINDA_HEX_CHARS) {
		return false;
	}
	for (size_t i = 0; i < len; i++) {
		char c = s[i];
		if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
			return false;
		}
	}
	return true;
}

bool linda_equal_ct(const void *a, const void *b, size_t len) {
	const volatile uint8_t *pa = (const volatile uint8_t *)a;
	const volatile uint8_t *pb = (const volatile uint8_t *)b;
	uint8_t diff = 0;
	for (size_t i = 0; i < len; i++) {
		diff |= (uint8_t)(pa[i] ^ pb[i]);
	}
	return diff == 0;
}

bool linda_random_bytes(void *buf, size_t len) {
	if (len > 0xFFFFFFFFu) {
		return false;
	}
	return RtlGenRandom(buf, (ULONG)len) != FALSE;
}

bool linda_handshake_proof(
	const char *token,
	const char *role,
	const char *first,
	const char *second,
	char out[LINDA_HEX_CHARS + 1]
) {
	if (!token || !token[0] || !role || !first || !second) {
		return false;
	}
	static const char label[] = "linda-wine-";
	size_t role_len = strlen(role);
	size_t first_len = strlen(first);
	size_t second_len = strlen(second);
	size_t msg_len = (sizeof(label) - 1) + role_len + 1 + first_len + 1 + second_len;
	char *msg = (char *)malloc(msg_len);
	if (!msg) {
		return false;
	}
	char *p = msg;
	memcpy(p, label, sizeof(label) - 1);
	p += sizeof(label) - 1;
	memcpy(p, role, role_len);
	p += role_len;
	*p++ = '\n';
	memcpy(p, first, first_len);
	p += first_len;
	*p++ = '\n';
	memcpy(p, second, second_len);

	uint8_t mac[LINDA_SHA256_BYTES];
	linda_hmac_sha256((const uint8_t *)token, strlen(token), (const uint8_t *)msg, msg_len, mac);
	free(msg);
	linda_hex(mac, sizeof(mac), out);
	SecureZeroMemory(mac, sizeof(mac));
	return true;
}
