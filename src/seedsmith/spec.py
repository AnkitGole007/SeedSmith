"""ChangeSpec: the strict plan for one seed's structure changes.

Vanilla values below come from the Java Edition 1.21.1 server jar
(data/minecraft/worldgen/structure_set/*.json and data/minecraft/tags/worldgen/biome/*.json),
read on 2026-12-26.
"""
from typing import Annotated, Dict, List, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

StructureName = Literal["village", "ancient_city", "buried_treasure", "ocean_monument"]

# data/minecraft/tags/worldgen/biome/is_overworld.json
OVERWORLD_BIOMES = frozenset(f"minecraft:{b}" for b in """
mushroom_fields deep_frozen_ocean frozen_ocean deep_cold_ocean cold_ocean deep_ocean ocean deep_lukewarm_ocean
lukewarm_ocean warm_ocean stony_shore swamp mangrove_swamp snowy_slopes snowy_plains snowy_beach
windswept_gravelly_hills grove windswept_hills snowy_taiga windswept_forest taiga plains meadow beach forest
old_growth_spruce_taiga flower_forest birch_forest dark_forest savanna_plateau savanna jungle badlands desert
wooded_badlands jagged_peaks stony_peaks frozen_river river ice_spikes old_growth_pine_taiga sunflower_plains
old_growth_birch_forest sparse_jungle bamboo_jungle eroded_badlands windswept_savanna cherry_grove frozen_peaks
dripstone_caves lush_caves deep_dark""".split())
# Biomes that reach the surface. A local run on seed 12345 found all 50 with /locate biome from spawn
# (PROGRESS.md, 2026-12-26). The 3 cave biomes have no surface climate entries.
SURFACE_BIOMES = OVERWORLD_BIOMES - {"minecraft:dripstone_caves", "minecraft:lush_caves", "minecraft:deep_dark"}


class Structure(BaseModel):
    """Vanilla facts for one structure family."""
    structure_set: str                 # file name in worldgen/structure_set
    locate: str                        # /locate structure target
    biome_tags: List[str]              # has_structure tags that decide where it can start
    add_tag: str                       # the tag that "add" extends
    placement: Dict[str, object]       # vanilla placement, copied from the jar


STRUCTURES: Dict[str, Structure] = {
    "village": Structure(
        structure_set="villages", locate="#minecraft:village",
        biome_tags=[f"village_{v}" for v in ("plains", "desert", "savanna", "snowy", "taiga")],
        add_tag="village_plains",  # "add" places the plains variant in the new biomes
        placement={"type": "minecraft:random_spread", "salt": 10387312, "separation": 8, "spacing": 34}),
    "ancient_city": Structure(
        structure_set="ancient_cities", locate="minecraft:ancient_city",
        biome_tags=["ancient_city"], add_tag="ancient_city",
        placement={"type": "minecraft:random_spread", "salt": 20083232, "separation": 8, "spacing": 24}),
    "buried_treasure": Structure(
        structure_set="buried_treasures", locate="minecraft:buried_treasure",
        biome_tags=["buried_treasure"], add_tag="buried_treasure",
        placement={"type": "minecraft:random_spread", "frequency": 0.01, "frequency_reduction_method": "legacy_type_2",
                   "locate_offset": [9, 0, 9], "salt": 0, "separation": 0, "spacing": 1}),
    "ocean_monument": Structure(
        structure_set="ocean_monuments", locate="minecraft:monument",
        biome_tags=["ocean_monument"], add_tag="ocean_monument",
        placement={"type": "minecraft:random_spread", "salt": 10387313, "separation": 5, "spacing": 32,
                   "spread_type": "triangular"}),
}

# The structure lists in the vanilla structure_set files, needed when "respace" rewrites a whole file
STRUCTURE_SET_ENTRIES: Dict[str, List[str]] = {
    "village": [f"minecraft:village_{v}" for v in ("plains", "desert", "savanna", "snowy", "taiga")],
    "ancient_city": ["minecraft:ancient_city"],
    "buried_treasure": ["minecraft:buried_treasure"],
    "ocean_monument": ["minecraft:monument"],
}


class _Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    structure: StructureName


class Remove(_Change):
    """The structure no longer generates anywhere."""
    op: Literal["remove"]


class Respace(_Change):
    """New grid in chunks: one structure per spacing x spacing region, at least separation chunks apart.
    Smaller spacing means more common. Vanilla villages are spacing 34, separation 8."""
    op: Literal["respace"]
    spacing: int = Field(ge=1, le=4096)
    separation: int = Field(ge=0, le=4095)

    @model_validator(mode="after")
    def separation_below_spacing(self) -> "Respace":
        if self.separation >= self.spacing:
            raise ValueError(f"separation ({self.separation}) must be less than spacing ({self.spacing})")
        return self


class Add(_Change):
    """The structure can also start in these overworld biomes."""
    op: Literal["add"]
    biomes: List[str] = Field(min_length=1, max_length=len(OVERWORLD_BIOMES))

    @field_validator("biomes")
    @classmethod
    def known_biomes(cls, biomes: List[str]) -> List[str]:
        unknown = [b for b in biomes if b not in OVERWORLD_BIOMES]
        if unknown:
            raise ValueError(f"not 1.21.1 overworld biomes: {unknown}")
        return biomes


class ClearRadius(_Change):
    """No start of the structure within radius blocks of x 0, z 0. The builder widens the grid and
    picks a salt so no predicted start chunk falls inside, so the structure gets rarer everywhere."""
    op: Literal["clear_radius"]
    radius: int = Field(ge=16, le=4096)

    @model_validator(mode="after")
    def has_a_grid(self) -> "ClearRadius":
        if self.structure == "buried_treasure":
            raise ValueError("buried_treasure can start in any chunk, so clear_radius cannot work. Use remove")
        return self


class SpawnBiome(BaseModel):
    """World spawn moves into this surface biome, the nearest one /locate biome finds from vanilla spawn.
    The pack sets it once with setworldspawn; the server check finds the coordinates."""
    model_config = ConfigDict(extra="forbid")
    op: Literal["spawn_biome"]
    biome: str

    @property
    def structure(self) -> str:
        return "spawn"  # so one_change_per_structure allows one spawn_biome per spec

    @field_validator("biome")
    @classmethod
    def surface_biome(cls, biome: str) -> str:
        if biome not in SURFACE_BIOMES:
            raise ValueError(f"not a 1.21.1 surface biome: {biome}")
        return biome


Change = Annotated[Union[Remove, Respace, Add, ClearRadius, SpawnBiome], Field(discriminator="op")]


class ChangeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed: int = Field(ge=-2**63, le=2**63 - 1)
    changes: List[Change] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def one_change_per_structure(self) -> "ChangeSpec":
        names = [c.structure for c in self.changes]
        repeated = sorted({n for n in names if names.count(n) > 1})
        if repeated:
            raise ValueError(f"one change per structure, repeated: {repeated}")
        return self
