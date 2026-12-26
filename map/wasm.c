// Seedsmith map: cubiomes (MIT, https://github.com/Cubitect/cubiomes) compiled to WebAssembly.
//
// Biomes come from cubiomes for Java 1.21.1 (MC_1_21_1). Structure start chunks come from our own
// port of RandomSpreadStructurePlacement, the same as seedsmith.verify.potential_chunk, so a pack's
// spacing, separation and salt can be any value (cubiomes' StructureConfig holds the region size in
// an int8, too small for wide clear_radius grids).
//
// Seeds are passed as two 32-bit halves, so the page needs no BigInt calls into WebAssembly.
#include <stdint.h>
#include <stdlib.h>

#include "finders.h"
#include "generator.h"
#include "util.h"

static Generator g;
static uint64_t world_seed;

static uint64_t join(uint32_t lo, uint32_t hi) { return ((uint64_t)hi << 32) | lo; }

void map_set_seed(uint32_t lo, uint32_t hi)
{
    static int ready = 0;
    if (!ready) { setupGenerator(&g, MC_1_21_1, 0); ready = 1; }
    world_seed = join(lo, hi);
    applySeed(&g, DIM_OVERWORLD, world_seed);
}

// --- java.util.Random, as in seedsmith.verify.JavaRandom
static uint64_t rnd;
static void rnd_seed(uint64_t s) { rnd = (s ^ 0x5DEECE66DULL) & ((1ULL << 48) - 1); }
static int rnd_next(int bits)
{
    rnd = (rnd * 0x5DEECE66DULL + 0xB) & ((1ULL << 48) - 1);
    return (int)(int64_t)(rnd >> (48 - bits));
}
static int rnd_int(int bound)
{
    if ((bound & -bound) == bound)
        return (int)(((int64_t)bound * rnd_next(31)) >> 31);
    int bits, val;
    do { bits = rnd_next(31); val = bits % bound; } while ((int64_t)bits - val + (bound - 1) >= (1LL << 31));
    return val;
}
static int64_t fdiv(int64_t a, int64_t b) { int64_t q = a / b; return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q; }

// Start chunk of the region (rx, rz): RandomSpreadStructurePlacement.getPotentialStructureChunk
static void potential(int spacing, int separation, int salt, int triangular, int rx, int rz, int *cx, int *cz)
{
    rnd_seed((uint64_t)((int64_t)rx * 341873128712LL + (int64_t)rz * 132897987541LL) + world_seed + (uint64_t)(int64_t)salt);
    int span = spacing - separation, ox, oz;
    if (triangular) {
        ox = (rnd_int(span) + rnd_int(span)) / 2;
        oz = (rnd_int(span) + rnd_int(span)) / 2;
    } else {
        ox = rnd_int(span);
        oz = rnd_int(span);
    }
    *cx = rx * spacing + ox;
    *cz = rz * spacing + oz;
}

// Writes (chunk x, chunk z) pairs for every region that overlaps the chunk box. Returns the count.
int map_starts(int spacing, int separation, int salt, int triangular,
               int cx0, int cz0, int cx1, int cz1, int *out, int max_pairs)
{
    int n = 0;
    for (int64_t rx = fdiv(cx0, spacing); rx <= fdiv(cx1, spacing); rx++)
        for (int64_t rz = fdiv(cz0, spacing); rz <= fdiv(cz1, spacing); rz++) {
            if (n >= max_pairs) return n;
            potential(spacing, separation, salt, triangular, (int)rx, (int)rz, &out[2 * n], &out[2 * n + 1]);
            n++;
        }
    return n;
}

// Biome ids for a w x h grid at the given scale (1, 4, 16, ...) and block height y. out holds w * h ints.
int map_biome_grid(int scale, int x0, int z0, int w, int h, int y, int *out)
{
    Range r = {scale, x0, z0, w, h, scale == 1 ? y : y >> 2, 1};
    int *cache = allocCache(&g, r);
    if (!cache) return 1;
    int err = genBiomes(&g, cache, r);
    for (int i = 0; i < w * h; i++) out[i] = cache[i];
    free(cache);
    return err;
}

int map_biome_at(int x, int y, int z) { return getBiomeAt(&g, 1, x, y, z); }

// cubiomes' own biome check for a vanilla start at block (x, z): the biome id it found, or 0
int map_viable(int structure_type, int x, int z) { return isViableStructurePos(structure_type, &g, x, z, 0); }

// Biome where 1.18+ checks a plains village start (the village_plains tag, which "add" extends):
// the centre of the plains start piece, at the top of the world, as cubiomes' isViableStructurePos does
int map_village_plains_biome(int x, int z)
{
    StructureVariant sv;
    getVariant(&sv, Village, MC_1_21_1, world_seed, x, z, plains);
    int64_t cx = x >> 4, cz = z >> 4;
    return getBiomeAt(&g, 4, (int)((cx * 32 + 2 * sv.x + sv.sx - 1) / 2 >> 2), 319 >> 2,
                      (int)((cz * 32 + 2 * sv.z + sv.sz - 1) / 2 >> 2));
}

const char *map_biome_name(int id) { return biome2str(MC_1_21_1, id); }

// 0xRRGGBB colour of a biome, from cubiomes' default palette
int map_biome_color(int id)
{
    static unsigned char colors[256][3];
    static int ready = 0;
    if (!ready) { initBiomeColors(colors); ready = 1; }
    if (id < 0 || id > 255) return 0;
    return (colors[id][0] << 16) | (colors[id][1] << 8) | colors[id][2];
}
