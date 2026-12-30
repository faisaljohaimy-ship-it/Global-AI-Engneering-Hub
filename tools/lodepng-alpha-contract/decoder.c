/* Decode one bounded noninterlaced RGBA PNG through the reviewed LodePNG build. */
#include "lodepng.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_INPUT (256u * 1024u)
#define MAX_DIMENSION 1024u

static uint32_t be32(const unsigned char *input) {
    return ((uint32_t)input[0] << 24) | ((uint32_t)input[1] << 16) |
           ((uint32_t)input[2] << 8) | input[3];
}

int main(void) {
    static const unsigned char png_header[] = {
        0x89, 'P', 'N', 'G', 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 'I', 'H', 'D', 'R'
    };
    static unsigned char input[MAX_INPUT + 1];
    const size_t length = fread(input, 1, sizeof(input), stdin);
    if (ferror(stdin) || length < 33 || length > MAX_INPUT ||
        memcmp(input, png_header, sizeof(png_header)) != 0 ||
        input[24] != 8 || input[25] != 6 || input[28] != 0) {
        puts("{\"status\":\"refused\",\"reason\":\"expected bounded noninterlaced 8-bit RGBA PNG\"}");
        return 2;
    }
    const uint32_t expected_width = be32(input + 16);
    const uint32_t expected_height = be32(input + 20);
    if (!expected_width || !expected_height ||
        expected_width > MAX_DIMENSION || expected_height > MAX_DIMENSION) {
        puts("{\"status\":\"refused\",\"reason\":\"PNG dimensions exceed the limit\"}");
        return 2;
    }
    unsigned width = 0;
    unsigned height = 0;
    unsigned char *pixels = NULL;
    LodePNGState state;
    lodepng_state_init(&state);
    state.info_raw.colortype = LCT_RGBA;
    state.info_raw.bitdepth = 8;
    state.decoder.zlibsettings.max_output_size = ((size_t)expected_width * 4u + 1u) * expected_height;
    const unsigned error = lodepng_decode(&pixels, &width, &height, &state, input, length);
    lodepng_state_cleanup(&state);
    if (error || pixels == NULL || width != expected_width || height != expected_height) {
        free(pixels);
        puts("{\"status\":\"refused\",\"reason\":\"PNG decode failed\"}");
        return 2;
    }
    unsigned transparent = 0;
    unsigned visible = 0;
    const size_t total = (size_t)width * height;
    for (size_t index = 0; index < total; ++index) {
        if (pixels[index * 4 + 3] == 0) {
            ++transparent;
        } else {
            ++visible;
        }
    }
    free(pixels);
    printf("{\"status\":\"decoded\",\"width\":%u,\"height\":%u,"
           "\"fully_transparent_pixels\":%u,\"visible_pixels\":%u}\n",
           width, height, transparent, visible);
    return 0;
}
