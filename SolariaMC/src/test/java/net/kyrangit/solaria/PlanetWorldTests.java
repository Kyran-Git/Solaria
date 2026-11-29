package net.kyrangit.solaria;

import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;
import com.mojang.serialization.Lifecycle;
import net.kyrangit.solaria.blueprint.*;
import net.kyrangit.solaria.dimension.*;
import net.minecraft.SharedConstants;
import net.minecraft.core.*;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.resources.RegistryOps;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.*;
import net.minecraft.world.level.biome.*;
import net.minecraft.world.level.chunk.*;
import net.minecraft.world.level.levelgen.Heightmap;

import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;

import java.nio.file.*;
import java.util.EnumMap;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * Plumbing check (synthetic) for planet worldgen and the lesson return anchor.
 *
 * <p>Fills real {@link ProtoChunk}s with the real generator and compares every
 * block against {@link Blueprint#voxelAt}, so a chunk-bounds or clipping mistake
 * fails here rather than in a lesson. This is never evidence of in-game
 * rendering, frame rate, or classroom load: no client or server is started.
 */
public final class PlanetWorldTests {
    private static int assertions;

    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var lookup = VanillaRegistries.createLookup();
        var biome = lookup.lookupOrThrow(Registries.BIOME).getOrThrow(Biomes.THE_VOID);
        // A one-entry biome registry is enough for chunk containers and keeps the test headless.
        var registry = new MappedRegistry<Biome>(Registries.BIOME, Lifecycle.stable());
        Registry.register(registry, Biomes.PLAINS, biome.value());
        registry.freeze();
        var factory = PalettedContainerFactory.create(
            new RegistryAccess.ImmutableRegistryAccess(List.of(registry)));
        var height = LevelHeightAccessor.create(-256, 512);
        // createSerializationContext (not RegistryOps.create) carries holder owners,
        // which the biome field needs when the generator is encoded back to JSON.
        var ops = lookup.createSerializationContext(JsonOps.INSTANCE);
        long started = System.nanoTime();

        for (var cls : AstronomyClass.values()) {
            checkShippedDimension(cls, ops, biome, factory, height);
        }
        checkRingsSurvive(biome);
        checkReturnAnchor();
        checkCutawayAndArrival(biome);
        checkPinnedFeatures(biome);
        checkLightingJson();
        checkInternalStructures(biome, factory, height);
        checkMoonPhases(biome, factory, height);

        reject(() -> new PlanetChunkGenerator(biome, "unknown", 1.0), "unknown class is rejected");
        reject(() -> new PlanetChunkGenerator(biome, "sun", 2.0), "over-cap scale is rejected");
        reject(() -> new LessonReturn(Level.OVERWORLD, Double.NaN, 0, 0, 0, 0, "creative"),
            "non-finite anchor coordinate is rejected");
        reject(() -> new LessonReturn(Level.OVERWORLD, 0, 0, 0, 0, 0, "not_a_mode"),
            "unknown anchor game mode is rejected");

        System.out.println("Planet world plumbing check (synthetic): " + assertions
            + " assertions passed in " + ((System.nanoTime() - started) / 1_000_000)
            + " ms. Not a classroom benchmark.");
    }

    /**
     * Decodes the shipped dimension file with the real codec, then verifies the generated
     * chunks match the blueprint exactly at a small scale, and stay void far from the body.
     */
    private static void checkShippedDimension(AstronomyClass cls, RegistryOps<com.google.gson.JsonElement> ops,
        Holder<Biome> biome, PalettedContainerFactory factory, LevelHeightAccessor height) throws Exception {
        var file = Path.of("src/main/resources/data/solariamod/dimension/" + cls.id() + ".json");
        var generatorJson = JsonParser.parseString(Files.readString(file))
            .getAsJsonObject().get("generator");
        check(generatorJson.getAsJsonObject().get("biome").getAsString().equals("solariamod:" + cls.id()),
            cls.id() + ": own biome reference");
        // This isolated generator test uses the vanilla registry, not the datapack loader.
        generatorJson.getAsJsonObject().addProperty("biome", "minecraft:the_void");
        var shipped = PlanetChunkGenerator.CODEC.codec().parse(ops, generatorJson).getOrThrow();
        check(shipped.blueprint().astronomyClass() == cls,
            cls.id() + ".json decodes to its own class");

        // A save file stores the generator, so an asymmetric codec would corrupt the world.
        var encoded = PlanetChunkGenerator.CODEC.codec().encodeStart(ops, shipped).getOrThrow();
        var reloaded = PlanetChunkGenerator.CODEC.codec().parse(ops, encoded).getOrThrow();
        check(reloaded.blueprint().hasSameVoxels(shipped.blueprint()),
            cls.id() + ": codec round-trip keeps identical voxels");

        check(shipped.halfExtent() <= 256,
            cls.id() + ": structure fits the 512-block dimension height");
        check(shipped.blockAt(shipped.viewingDistance(), 0, 0).isAir(),
            cls.id() + ": arrival position is outside the structure");
        check(shipped.blockAt(Integer.MIN_VALUE, Integer.MAX_VALUE, Integer.MIN_VALUE).isAir(),
            cls.id() + ": extreme coordinates do not overflow into solid blocks");

        // Exhaustive comparison at a small scale: every block of every chunk touching the body.
        var small = new PlanetChunkGenerator(biome, cls.id(), 0.05);
        int bound = small.halfExtent();
        for (int cx = -1; cx <= 0; cx++) {
            for (int cz = -1; cz <= 0; cz++) {
                var chunk = new ProtoChunk(new ChunkPos(cx, cz), UpgradeData.EMPTY, height, factory, null);
                check(small.fillFromNoise(null, null, null, chunk).join() == chunk,
                    cls.id() + ": generator completes with the chunk it was given");
                checkChunkMatchesBlueprint(cls, small, chunk, height, bound, cx, cz);
            }
        }

        // Distant chunks must cost nothing and contain nothing.
        var far = new ProtoChunk(new ChunkPos(100, -100), UpgradeData.EMPTY, height, factory, null);
        shipped.fillFromNoise(null, null, null, far).join();
        for (int y = -256; y < 256; y += 16) {
            check(far.getBlockState(new BlockPos(1600, y, -1600)).isAir(),
                cls.id() + ": chunks away from the body stay void");
        }
    }

    private static void checkChunkMatchesBlueprint(AstronomyClass cls, PlanetChunkGenerator generator,
        ProtoChunk chunk, LevelHeightAccessor height, int bound, int cx, int cz) {
        for (int x = cx * 16; x < cx * 16 + 16; x++) {
            for (int z = cz * 16; z < cz * 16 + 16; z++) {
                int firstFreeY = -256;
                for (int y = -bound - 1; y <= bound + 1; y++) {
                    var placed = chunk.getBlockState(new BlockPos(x, y, z));
                    check(placed.equals(generator.blockAt(x, y, z)),
                        cls.id() + ": chunk block matches the blueprint at " + x + "," + y + "," + z);
                    if (!placed.isAir()) {
                        firstFreeY = y + 1;
                    }
                }
                check(generator.getBaseHeight(x, z, Heightmap.Types.WORLD_SURFACE_WG, height, null) == firstFreeY,
                    cls.id() + ": reported base height matches the blocks written");
                check(chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, x & 15, z & 15) == firstFreeY - 1,
                    cls.id() + ": primed heightmap matches the blocks written");
                check(generator.getBaseColumn(x, z, height, null).getBlock(0)
                        .equals(generator.blockAt(x, 0, z)),
                    cls.id() + ": base column agrees with the blueprint");
            }
        }
    }

    /**
     * Ring extents are wider than the body, so clipping to the primary diameter would erase them.
     * Saturn and Neptune rings are equatorial and Uranus's is tilted 97.77 deg, so this scans all three
     * axis-aligned planes through the origin rather than assuming an orientation.
     */
    private static void checkRingsSurvive(Holder<Biome> biome) {
        for (var cls : new AstronomyClass[]{AstronomyClass.SATURN, AstronomyClass.URANUS, AstronomyClass.NEPTUNE}) {
            var generator = new PlanetChunkGenerator(biome, cls.id(), 1.0);
            int bound = generator.halfExtent();
            // Strictly outside the primary globe relief envelope: anything solid here can only be ring.
            int beyondBody = (int) Math.ceil((generator.blueprint().diameter() / 2.0)
                * (1.0 + BlueprintGenerator.MAX_RELIEF_FRAC)) + 2;
            check(bound > beyondBody, cls.id() + ": ring extends the bounds past the body");
            boolean ringFound = false;
            for (int a = beyondBody; a <= bound && !ringFound; a++) {
                for (int b = -bound; b <= bound; b++) {
                    if (!generator.blockAt(0, a, b).isAir() || !generator.blockAt(a, 0, b).isAir()
                        || !generator.blockAt(a, b, 0).isAir() || !generator.blockAt(b, a, 0).isAir()) {
                        ringFound = true;
                        break;
                    }
                }
            }
            check(ringFound, cls.id() + ": ring blocks survive beyond the primary diameter");
        }
    }

    /** The anchor is written to player data, so it must survive a serialisation round-trip. */
    private static void checkReturnAnchor() {
        var anchor = new LessonReturn(Level.NETHER, 12.25, 80.5, -91.75, 73.5f, -22.25f, "adventure");
        var stored = LessonReturn.CODEC.encodeStart(JsonOps.INSTANCE, anchor).getOrThrow();
        check(LessonReturn.CODEC.parse(JsonOps.INSTANCE, stored).getOrThrow().equals(anchor),
            "lesson return anchor survives a persistence round-trip");
    }

    /**
     * Each body is cut open on the +X/+Z quadrant, and the arrival camera sits on that diagonal,
     * so the layered interior and a multi-material surface must both be in view on arrival.
     */
    private static void checkCutawayAndArrival(Holder<Biome> biome) {
        var cores = new EnumMap<AstronomyClass, Block>(AstronomyClass.class);
        cores.put(AstronomyClass.SUN, Blocks.GLOWSTONE);
        cores.put(AstronomyClass.EARTH, Blocks.GOLD_BLOCK);
        cores.put(AstronomyClass.MOON, Blocks.IRON_BLOCK);
        cores.put(AstronomyClass.MARS, Blocks.RAW_IRON_BLOCK);
        cores.put(AstronomyClass.JUPITER, Blocks.DEEPSLATE);
        cores.put(AstronomyClass.VENUS, Blocks.IRON_BLOCK);
        cores.put(AstronomyClass.SATURN, Blocks.DEEPSLATE);
        cores.put(AstronomyClass.URANUS, Blocks.DEEPSLATE);
        cores.put(AstronomyClass.NEPTUNE, Blocks.DEEPSLATE);
        cores.put(AstronomyClass.MERCURY, Blocks.IRON_BLOCK);

        for (var cls : AstronomyClass.values()) {
            var gen = new PlanetChunkGenerator(biome, cls.id(), 1.0);
            int bound = gen.halfExtent();
            int radius = gen.blueprint().diameter() / 2;

            check(!gen.blockAt(0, 0, 0).isAir(), cls.id() + ": centre stays solid beside the cutaway");
            check(gen.blockAt(1, 0, 1).is(cores.get(cls)),
                cls.id() + ": cutaway exposes the " + cores.get(cls) + " core");

            var interior = new HashSet<Block>();
            for (int k = 1; k * Math.sqrt(2) < radius; k++) {
                var state = gen.blockAt(k, 0, k);
                if (!state.isAir()) interior.add(state.getBlock());
            }
            check(interior.size() >= 2, cls.id() + ": cutaway shows several interior layers, got " + interior);

            // Surface shell outside the cutaway, sampled over latitude and longitude.
            var surface = new HashSet<Block>();
            for (int lat = -60; lat <= 60; lat += 15) {
                for (int lon = 90; lon < 360; lon += 5) {
                    double phi = Math.toRadians(lat), theta = Math.toRadians(lon);
                    double r = radius * 0.97;
                    var state = gen.blockAt((int) Math.round(r * Math.cos(phi) * Math.cos(theta)),
                        (int) Math.round(r * Math.sin(phi)), (int) Math.round(r * Math.cos(phi) * Math.sin(theta)));
                    if (!state.isAir()) surface.add(state.getBlock());
                }
            }
            check(surface.size() >= 2, cls.id() + ": surface uses several palette blocks, got " + surface);

            double ax = gen.arrivalX(), ay = gen.arrivalY(), az = gen.arrivalZ();
            check(gen.blockAt((int) Math.floor(ax), (int) Math.floor(ay), (int) Math.floor(az)).isAir()
                    && gen.blockAt((int) Math.floor(ax), (int) Math.floor(ay) + 1, (int) Math.floor(az)).isAir(),
                cls.id() + ": arrival point is open space");
            check(Math.hypot(ax, az) > bound, cls.id() + ": arrival point is outside the structure");
            check(ax > 0 && az > 0, cls.id() + ": arrival point faces the cutaway quadrant");
            check(ay > 0 && ay < bound, cls.id() + ": arrival point is raised but within the dimension");
            check(Math.abs(gen.arrivalYaw() - 135.0f) < 0.01f, cls.id() + ": arrival yaw faces the origin");
            check(gen.arrivalPitch() > 0f && gen.arrivalPitch() < 45f,
                cls.id() + ": arrival pitch looks down at the planet");
        }
    }

    /** Features students are asked to identify must face the arrival camera, not be left to the seed. */
    private static void checkPinnedFeatures(Holder<Biome> biome) {
        var jupiter = new PlanetChunkGenerator(biome, AstronomyClass.JUPITER.id(), 1.0);
        double jr = jupiter.blueprint().diameter() / 2.0;
        double spotX = 0.9701425001453319, spotZ = -0.24253562503633297;
        check(jupiter.blockAt((int) Math.round(jr * 0.95 * spotX), (int) Math.round(-0.25 * jr),
                (int) Math.round(jr * 0.95 * spotZ)).is(Blocks.RED_CONCRETE),
            "jupiter: Great Red Spot is on the +X face");

        var neptune = new PlanetChunkGenerator(biome, AstronomyClass.NEPTUNE.id(), 1.0);
        double nr = neptune.blueprint().diameter() / 2.0;
        double[] storm = {0.9407208683835973, 0.18814417367671946, -0.2822162605150792};
        check(neptune.blockAt((int) Math.round(nr * 0.98 * storm[0]), (int) Math.round(nr * 0.98 * storm[1]),
                (int) Math.round(nr * 0.98 * storm[2])).is(Blocks.BLACKSTONE),
            "neptune: Great Dark Spot is on the +X face");
    }

    /** Planets must be lit well enough to read dark palette blocks, and fog must not hide the body. */
    private static void checkLightingJson() throws Exception {
        for (var cls : AstronomyClass.values()) {
            var type = readJson("src/main/resources/data/solariamod/dimension_type/" + cls.id() + ".json");
            double expected = cls == AstronomyClass.SUN ? 1.0 : 0.75;
            check(type.get("ambient_light").getAsDouble() == expected,
                cls.id() + ": ambient_light is " + expected);
            check(type.get("cardinal_light").getAsString().equals("nether"),
                cls.id() + ": cardinal_light is nether");
            var typeAttrs = type.getAsJsonObject("attributes");
            String expectedAmbient = cls == AstronomyClass.SUN ? "#ffffff" : "#d9d9d9";
            check(typeAttrs.get("minecraft:visual/ambient_light_color").getAsString().equalsIgnoreCase(expectedAmbient),
                cls.id() + ": ambient_light_color is " + expectedAmbient);
            check(typeAttrs.get("minecraft:visual/sky_light_factor").getAsDouble() == 0.0,
                cls.id() + ": sky_light_factor is 0.0");
            check(typeAttrs.get("minecraft:visual/fog_start_distance").getAsInt() == 640,
                cls.id() + ": dimension fog_start_distance clears the planet");
            check(typeAttrs.get("minecraft:visual/fog_end_distance").getAsInt() == 768,
                cls.id() + ": dimension fog reaches past the planet");
            var biome = readJson("src/main/resources/data/solariamod/worldgen/biome/" + cls.id() + ".json");
            var biomeAttrs = biome.getAsJsonObject("attributes");
            check(biomeAttrs.get("minecraft:visual/fog_start_distance").getAsInt() == 640,
                cls.id() + ": biome fog_start_distance clears the planet");
            check(biomeAttrs.get("minecraft:visual/fog_end_distance").getAsInt() == 768,
                cls.id() + ": biome fog reaches past the planet");
        }
    }

    private static com.google.gson.JsonObject readJson(String path) throws Exception {
        String text = Files.readString(Path.of(path));
        if (text.startsWith("\uFEFF")) text = text.substring(1);
        return JsonParser.parseString(text).getAsJsonObject();
    }

    private static void checkInternalStructures(
        Holder<Biome> biome,
        PalettedContainerFactory factory,
        LevelHeightAccessor height
    ) {
        for (var cls : AstronomyClass.values()) {
            var tiny = new PlanetChunkGenerator(biome, cls.id(), 0.05);
            check(tiny.internalStructure() == null, cls.id() + ": tiny scale 0.05 omits internal structure");

            var gen = new PlanetChunkGenerator(biome, cls.id(), 1.0);
            InternalStructure s = gen.internalStructure();
            check(s != null, cls.id() + ": internal structure created at 1.0x");
            check(s.minY() >= -256 && s.maxY() <= 255, cls.id() + ": internal column fits dimension Y bounds");
            check(s.minX() > gen.viewingDistance() + 5, cls.id() + ": clear air east of viewingDistance");
            check(gen.blockAt(gen.viewingDistance(), 0, 0).isAir(), cls.id() + ": viewingDistance stands in air");
            check(gen.blockAt((int) Math.floor(gen.arrivalX()), (int) Math.floor(gen.arrivalY()),
                (int) Math.floor(gen.arrivalZ())).isAir(), cls.id() + ": arrival block is air");
            check(s.maxX() - s.minX() + 1 == 17 && s.maxZ() - s.minZ() + 1 == 17,
                cls.id() + ": 17x17 horizontal footprint");

            InternalStructure second = InternalStructure.forClass(cls, gen.halfExtent(), gen.blueprint().palette());
            for (int i = 0; i < s.layers().size(); i++) {
                InternalStructure.LayerSpan span = s.layers().get(i);
                check(span.height() >= InternalStructure.MIN_LAYER_BLOCKS,
                    cls.id() + " layer " + span.layer().name() + ": height >= 6");
                int midY = (span.minY() + span.maxY()) / 2;
                check(s.voxelAt(s.centerX(), midY, 0) == second.voxelAt(s.centerX(), midY, 0),
                    cls.id() + ": layer sampling deterministic");
                var centerBlock = gen.blockAt(s.centerX(), midY, 0);
                check(!centerBlock.isAir() && !centerBlock.is(Blocks.BLACK_CONCRETE) && !centerBlock.is(Blocks.SEA_LANTERN),
                    cls.id() + " layer " + span.layer().name() + ": center populated with stratum material");
                if (i + 1 < s.layers().size()) {
                    check(gen.blockAt(s.centerX(), span.maxY() + 1, 0).is(Blocks.BLACK_CONCRETE),
                        cls.id() + ": black_concrete divider after " + span.layer().name());
                }
            }

            check(gen.blockAt(s.minX(), s.minY(), s.minZ()).is(Blocks.SEA_LANTERN),
                cls.id() + ": bottom corner beacon is sea_lantern");
            check(gen.blockAt(s.maxX(), s.maxY(), s.maxZ()).is(Blocks.SEA_LANTERN),
                cls.id() + ": top corner beacon is sea_lantern");
            check(gen.blockAt(s.centerX(), s.minY(), s.centerZ()).is(Blocks.BLACKSTONE),
                cls.id() + ": bottom plinth is blackstone");
            check(gen.blockAt(s.centerX(), s.maxY(), s.centerZ()).isAir(),
                cls.id() + ": top crown center stays open");

            // Check real chunk fill across the column center.
            ChunkPos colChunkPos = new ChunkPos(s.centerX() >> 4, s.centerZ() >> 4);
            var colChunk = new ProtoChunk(colChunkPos, UpgradeData.EMPTY, height, factory, null);
            gen.fillFromNoise(null, null, null, colChunk).join();
            int expectedHeight = height.getMinY();
            for (int y = s.minY(); y <= s.maxY(); y++) {
                var expected = gen.blockAt(s.centerX(), y, s.centerZ());
                var placed = colChunk.getBlockState(new BlockPos(s.centerX(), y, s.centerZ()));
                check(placed.equals(expected), cls.id() + ": fillFromNoise places internal voxel at y=" + y);
                if (Heightmap.Types.WORLD_SURFACE_WG.isOpaque().test(placed)) {
                    expectedHeight = y + 1;
                }
            }
            check(gen.getBaseHeight(s.centerX(), s.centerZ(), Heightmap.Types.WORLD_SURFACE_WG, height, null) == expectedHeight,
                cls.id() + ": getBaseHeight matches column top");
        }
    }

    private static void checkMoonPhases(
        Holder<Biome> biome,
        PalettedContainerFactory factory,
        LevelHeightAccessor height
    ) {
        for (var cls : AstronomyClass.values()) {
            if (cls != AstronomyClass.MOON) {
                var other = new PlanetChunkGenerator(biome, cls.id(), 1.0);
                check(other.moonPhasesStructure() == null,
                    cls.id() + ": non-moon class omits moonPhasesStructure");
            }
        }

        var tinyMoon = new PlanetChunkGenerator(biome, AstronomyClass.MOON.id(), 0.05);
        check(tinyMoon.moonPhasesStructure() == null,
            "moon: tiny scale 0.05 omits moonPhasesStructure");

        var moon = new PlanetChunkGenerator(biome, AstronomyClass.MOON.id(), 1.0);
        MoonPhasesStructure gallery = moon.moonPhasesStructure();
        check(gallery != null, "moon: 1.0x creates moonPhasesStructure");
        check(gallery.phases().size() == 8, "moon: 8 major phase structures created");

        check(gallery.minY() >= -256 && gallery.maxY() <= 255, "moon: phases fit dimension Y bounds");
        check(gallery.minX() >= -256 && gallery.maxX() <= 255, "moon: phases fit dimension X bounds");
        check(gallery.minZ() >= -256 && gallery.maxZ() <= 255, "moon: phases fit dimension Z bounds");
        check(gallery.maxX() < -moon.halfExtent(), "moon: phases sit strictly west of Moon body");
        check(gallery.maxX() < moon.arrivalX() && gallery.maxX() < moon.viewingDistance(),
            "moon: phases sit clear of arrival point and viewingDistance");
        InternalStructure interior = moon.internalStructure();
        check(interior != null && gallery.maxX() < interior.minX(),
            "moon: phases sit clear of internal structure column");

        MoonPhasesStructure.Phase[] expectedOrder = {
            MoonPhasesStructure.Phase.NEW_MOON,
            MoonPhasesStructure.Phase.WAXING_CRESCENT,
            MoonPhasesStructure.Phase.FIRST_QUARTER,
            MoonPhasesStructure.Phase.WAXING_GIBBOUS,
            MoonPhasesStructure.Phase.FULL_MOON,
            MoonPhasesStructure.Phase.WANING_GIBBOUS,
            MoonPhasesStructure.Phase.THIRD_QUARTER,
            MoonPhasesStructure.Phase.WANING_CRESCENT
        };

        MoonPhasesStructure second = MoonPhasesStructure.forMoon(moon.halfExtent(), moon.blueprint().palette());

        Set<Block> sunlitBlocks = Set.of(
            Blocks.LIGHT_GRAY_CONCRETE,
            Blocks.SMOOTH_STONE,
            Blocks.DIORITE,
            Blocks.CALCITE,
            Blocks.WHITE_CONCRETE,
            Blocks.ANDESITE
        );
        Set<Block> darkBlocks = Set.of(
            Blocks.BLACK_CONCRETE,
            Blocks.COAL_BLOCK,
            Blocks.BLACKSTONE,
            Blocks.SMOOTH_BASALT
        );

        for (int i = 0; i < 8; i++) {
            MoonPhasesStructure.PhaseStructure p = gallery.phases().get(i);
            check(p.phase() == expectedOrder[i], "moon phase index " + i + " is " + expectedOrder[i].id());
            check(p.phase().order() == i + 1, p.phase().id() + ": order is " + (i + 1));

            if (i > 0) {
                MoonPhasesStructure.PhaseStructure prev = gallery.phases().get(i - 1);
                check(prev.minZ() - p.maxZ() >= 2,
                    "moon phases gap between " + prev.phase().id() + " and " + p.phase().id());
                int gapZ = (prev.minZ() + p.maxZ()) / 2;
                for (int y = p.minY(); y <= p.maxY(); y++) {
                    check(moon.blockAt(p.centerX(), y, gapZ).isAir(),
                        "moon phases air gap clear at z=" + gapZ + ", y=" + y);
                }
                check(moon.getBaseHeight(p.centerX(), gapZ, Heightmap.Types.WORLD_SURFACE_WG, height, null) == height.getMinY(),
                    "moon phases air gap base height is minY at z=" + gapZ);
            }

            // Determinism across repeated forMoon calls.
            for (int x = p.minX(); x <= p.maxX(); x++) {
                for (int y = p.minY(); y <= p.maxY(); y++) {
                    for (int z = p.minZ(); z <= p.maxZ(); z++) {
                        check(gallery.voxelAt(x, y, z) == second.voxelAt(x, y, z),
                            p.phase().id() + ": deterministic voxel at " + x + "," + y + "," + z);
                    }
                }
            }

            // Sphere core & 3D illumination orientation checks on +X/-X/+Z/-Z.
            check(moon.blockAt(p.centerX(), p.centerY(), p.centerZ()).is(Blocks.STONE),
                p.phase().id() + ": sphere core is stone");

            int r = p.radius();
            int[][] cardinalOffsets = {
                { r, 0, 0 },
                { -r, 0, 0 },
                { 0, 0, r },
                { 0, 0, -r }
            };
            for (int[] offset : cardinalOffsets) {
                int ox = offset[0], oy = offset[1], oz = offset[2];
                double nx = Math.signum(ox);
                double nz = Math.signum(oz);
                double dot = nx * p.phase().sunDirX() + nz * p.phase().sunDirZ();
                Block b = moon.blockAt(p.centerX() + ox, p.centerY() + oy, p.centerZ() + oz).getBlock();
                if (dot > 0.06) {
                    check(sunlitBlocks.contains(b),
                        p.phase().id() + ": sunlit block at offset (" + ox + "," + oz + "), got " + b);
                } else if (dot < -0.06) {
                    check(darkBlocks.contains(b),
                        p.phase().id() + ": dark block at offset (" + ox + "," + oz + "), got " + b);
                }
            }

            // Standalone plinth check at p.minY() and air gap beneath the sphere.
            int pw = MoonPhasesStructure.PLINTH_HALF_WIDTH;
            for (int dx = -pw - 1; dx <= pw + 1; dx++) {
                for (int dz = -pw - 1; dz <= pw + 1; dz++) {
                    var plinthBlock = moon.blockAt(p.centerX() + dx, p.minY(), p.centerZ() + dz);
                    if (Math.abs(dx) <= pw && Math.abs(dz) <= pw) {
                        boolean corner = Math.abs(dx) == pw && Math.abs(dz) == pw;
                        check(plinthBlock.is(corner ? Blocks.SEA_LANTERN : Blocks.BLACKSTONE),
                            p.phase().id() + ": plinth block at (" + dx + "," + dz + ")");
                    } else {
                        check(plinthBlock.isAir(),
                            p.phase().id() + ": outside plinth stays air at (" + dx + "," + dz + ")");
                    }
                }
            }
            check(moon.blockAt(p.centerX(), p.minY() + 1, p.centerZ()).isAir(),
                p.phase().id() + ": air gap above plinth");

            // Real ProtoChunk fillFromNoise + getBaseHeight check spanning the phase.
            int minChunkX = p.minX() >> 4, maxChunkX = p.maxX() >> 4;
            int minChunkZ = p.minZ() >> 4, maxChunkZ = p.maxZ() >> 4;
            for (int cx = minChunkX; cx <= maxChunkX; cx++) {
                for (int cz = minChunkZ; cz <= maxChunkZ; cz++) {
                    var chunk = new ProtoChunk(new ChunkPos(cx, cz), UpgradeData.EMPTY, height, factory, null);
                    moon.fillFromNoise(null, null, null, chunk).join();
                    int x0 = Math.max(cx << 4, p.minX()), x1 = Math.min((cx << 4) + 15, p.maxX());
                    int z0 = Math.max(cz << 4, p.minZ()), z1 = Math.min((cz << 4) + 15, p.maxZ());
                    for (int x = x0; x <= x1; x++) {
                        for (int z = z0; z <= z1; z++) {
                            int expectedTop = height.getMinY();
                            for (int y = p.minY(); y <= p.maxY(); y++) {
                                var expected = moon.blockAt(x, y, z);
                                var placed = chunk.getBlockState(new BlockPos(x, y, z));
                                check(placed.equals(expected),
                                    p.phase().id() + ": chunk block matches at " + x + "," + y + "," + z);
                                if (Heightmap.Types.WORLD_SURFACE_WG.isOpaque().test(placed)) {
                                    expectedTop = y + 1;
                                }
                            }
                            check(moon.getBaseHeight(x, z, Heightmap.Types.WORLD_SURFACE_WG, height, null) == expectedTop,
                                p.phase().id() + ": getBaseHeight matches at " + x + "," + z);
                        }
                    }
                }
            }
        }

        // Explicit key phase orientation assertions (viewer on +X looking West).
        var newMoon = gallery.phases().get(0);
        check(darkBlocks.contains(moon.blockAt(newMoon.centerX() + newMoon.radius(), newMoon.centerY(), newMoon.centerZ()).getBlock()),
            "new_moon: +X face is dark");
        var fullMoon = gallery.phases().get(4);
        check(sunlitBlocks.contains(moon.blockAt(fullMoon.centerX() + fullMoon.radius(), fullMoon.centerY(), fullMoon.centerZ()).getBlock()),
            "full_moon: +X face is sunlit");
        var firstQuarter = gallery.phases().get(2);
        check(sunlitBlocks.contains(moon.blockAt(firstQuarter.centerX(), firstQuarter.centerY(), firstQuarter.centerZ() - firstQuarter.radius()).getBlock()),
            "first_quarter: -Z (viewer right) is sunlit");
        check(darkBlocks.contains(moon.blockAt(firstQuarter.centerX(), firstQuarter.centerY(), firstQuarter.centerZ() + firstQuarter.radius()).getBlock()),
            "first_quarter: +Z (viewer left) is dark");
        var thirdQuarter = gallery.phases().get(6);
        check(sunlitBlocks.contains(moon.blockAt(thirdQuarter.centerX(), thirdQuarter.centerY(), thirdQuarter.centerZ() + thirdQuarter.radius()).getBlock()),
            "third_quarter: +Z (viewer left) is sunlit");
        check(darkBlocks.contains(moon.blockAt(thirdQuarter.centerX(), thirdQuarter.centerY(), thirdQuarter.centerZ() - thirdQuarter.radius()).getBlock()),
            "third_quarter: -Z (viewer right) is dark");
    }

    private static void reject(Runnable action, String message) {
        try {
            action.run();
        } catch (IllegalArgumentException | BlueprintException expected) {
            check(true, message);
            return;
        }
        throw new AssertionError("Planet world check failed: " + message);
    }

    private static void check(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError("Planet world check failed: " + message);
        }
        assertions++;
    }
}

