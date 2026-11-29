package net.kyrangit.solaria.blueprint;

import java.util.ArrayList;
import java.util.List;

/**
 * Deterministic 8-major-moon-phase standalone 3D voxel structures placed west (-X) of the Moon.
 *
 * <p>A viewer standing on the Moon or at the arrival platform (+X) looking west (-X) sees
 * all eight major lunar phases arranged south-to-north along Z (from New Moon at +105 to
 * Waning Crescent at -105), each sharing the same tidally locked lunar mare/highland pattern
 * illuminated by the Sun direction corresponding to its phase angle.
 */
public final class MoonPhasesStructure {

	public static final int SPHERE_RADIUS = 10;
	public static final int PHASE_SPACING = 30;
	public static final int CENTER_OFFSET_PAST_EXTENT = 46;
	public static final int CENTER_Y = 5;
	public static final int PLINTH_HALF_WIDTH = 4;
	public static final int PLINTH_GAP = 3;

	private static final double SPHERE_RADIUS_LIMIT_SQ = (SPHERE_RADIUS + 0.35) * (SPHERE_RADIUS + 0.35);
	private static final double TERMINATOR_HALF_WIDTH = 0.06;
	private static final double MARE_THRESHOLD = 0.42;
	private static final int LUNAR_ALBEDO_SEED = 0x40070003;

	/**
	 * The eight major lunar phases in astronomical progression from New Moon through Waning Crescent.
	 *
	 * <p>Viewer stands on +X looking west (-X): +X faces the viewer, -Z is viewer-right
	 * (Northern Hemisphere waxing side), and +Z is viewer-left (waning side).
	 * For index {@code i} in {@code 0..7}, {@code theta = i * 45°} and the Sun direction is
	 * {@code L = (-cos(theta), 0, -sin(theta))}.
	 */
	public enum Phase {
		NEW_MOON("new_moon", "New Moon", "0% lit", "Near side faces away from the Sun", 1, 0),
		WAXING_CRESCENT("waxing_crescent", "Waxing Crescent", "~25% lit", "Growing sunlit sliver on the right", 2, 45),
		FIRST_QUARTER("first_quarter", "First Quarter", "50% lit", "Right half of the visible disk is lit", 3, 90),
		WAXING_GIBBOUS("waxing_gibbous", "Waxing Gibbous", "~75% lit", "More than half lit and growing", 4, 135),
		FULL_MOON("full_moon", "Full Moon", "100% lit", "Entire near side faces the Sun", 5, 180),
		WANING_GIBBOUS("waning_gibbous", "Waning Gibbous", "~75% lit", "More than half lit and shrinking", 6, 225),
		THIRD_QUARTER("third_quarter", "Third (Last) Quarter", "50% lit", "Left half of the visible disk is lit", 7, 270),
		WANING_CRESCENT("waning_crescent", "Waning Crescent", "~25% lit", "Shrinking sliver before New Moon", 8, 315);

		private final String id;
		private final String displayName;
		private final String illuminationLabel;
		private final String description;
		private final int order;
		private final int phaseAngleDegrees;
		private final double sunDirX;
		private final double sunDirZ;

		Phase(String id, String displayName, String illuminationLabel, String description,
		      int order, int phaseAngleDegrees) {
			this.id = id;
			this.displayName = displayName;
			this.illuminationLabel = illuminationLabel;
			this.description = description;
			this.order = order;
			this.phaseAngleDegrees = phaseAngleDegrees;
			double rad = Math.toRadians(phaseAngleDegrees);
			this.sunDirX = snapZero(-Math.cos(rad));
			this.sunDirZ = snapZero(-Math.sin(rad));
		}

		private static double snapZero(double value) {
			return Math.abs(value) < 1e-12 ? 0.0 : value;
		}

		public String id() {
			return id;
		}

		public String displayName() {
			return displayName;
		}

		public String illuminationLabel() {
			return illuminationLabel;
		}

		public String description() {
			return description;
		}

		public int order() {
			return order;
		}

		public int phaseAngleDegrees() {
			return phaseAngleDegrees;
		}

		public double sunDirX() {
			return sunDirX;
		}

		public double sunDirZ() {
			return sunDirZ;
		}
	}

	/** World-space bounds and metadata for a single standalone lunar phase display. */
	public record PhaseStructure(
		Phase phase,
		int centerX,
		int centerY,
		int centerZ,
		int radius,
		int minX,
		int maxX,
		int minY,
		int maxY,
		int minZ,
		int maxZ
	) {
		public boolean contains(int x, int y, int z) {
			return x >= minX && x <= maxX
				&& y >= minY && y <= maxY
				&& z >= minZ && z <= maxZ;
		}
	}

	private final List<PhaseStructure> phases;
	private final int centerX;
	private final int centerY;
	private final int centerZ;
	private final int minX;
	private final int maxX;
	private final int minY;
	private final int maxY;
	private final int minZ;
	private final int maxZ;

	private final int coreBlock;
	private final int frameBlock;
	private final int beaconBlock;
	private final MaterialRamp sunlitHighlandRamp;
	private final MaterialRamp sunlitMareRamp;
	private final MaterialRamp terminatorRamp;
	private final MaterialRamp nightRamp;

	private MoonPhasesStructure(int planetHalfExtent, MaterialPalette palette) {
		this.centerX = -(planetHalfExtent + CENTER_OFFSET_PAST_EXTENT);
		this.centerY = CENTER_Y;
		this.centerZ = 0;
		this.minX = this.centerX - SPHERE_RADIUS;
		this.maxX = this.centerX + SPHERE_RADIUS;
		this.minY = CENTER_Y - SPHERE_RADIUS - PLINTH_GAP;
		this.maxY = CENTER_Y + SPHERE_RADIUS;

		Phase[] allPhases = Phase.values();
		List<PhaseStructure> built = new ArrayList<>(allPhases.length);
		int overallMinZ = Integer.MAX_VALUE;
		int overallMaxZ = Integer.MIN_VALUE;
		for (int i = 0; i < allPhases.length; i++) {
			int phaseCenterZ = (int) Math.round((3.5 - i) * PHASE_SPACING);
			int pMinZ = phaseCenterZ - SPHERE_RADIUS;
			int pMaxZ = phaseCenterZ + SPHERE_RADIUS;
			built.add(new PhaseStructure(
				allPhases[i],
				this.centerX,
				CENTER_Y,
				phaseCenterZ,
				SPHERE_RADIUS,
				this.minX,
				this.maxX,
				this.minY,
				this.maxY,
				pMinZ,
				pMaxZ
			));
			overallMinZ = Math.min(overallMinZ, pMinZ);
			overallMaxZ = Math.max(overallMaxZ, pMaxZ);
		}
		this.phases = List.copyOf(built);
		this.minZ = overallMinZ;
		this.maxZ = overallMaxZ;

		this.coreBlock = palette.indexOf(Palette.STONE);
		this.frameBlock = palette.indexOf(Palette.BLACKSTONE);
		this.beaconBlock = palette.indexOf(Palette.SEA_LANTERN);
		this.sunlitHighlandRamp = MaterialRamp.of(
			palette,
			Palette.LIGHT_GRAY_CONCRETE,
			Palette.SMOOTH_STONE,
			Palette.DIORITE,
			Palette.CALCITE,
			Palette.WHITE_CONCRETE
		);
		this.sunlitMareRamp = MaterialRamp.of(
			palette,
			Palette.ANDESITE,
			Palette.LIGHT_GRAY_CONCRETE
		);
		this.terminatorRamp = MaterialRamp.of(
			palette,
			Palette.GRAY_CONCRETE,
			Palette.TUFF,
			Palette.ANDESITE
		);
		// Heavily weight BLACK_CONCRETE and COAL_BLOCK so the unlit hemisphere contrasts crisply.
		this.nightRamp = MaterialRamp.of(
			palette,
			Palette.BLACK_CONCRETE,
			Palette.BLACK_CONCRETE,
			Palette.COAL_BLOCK,
			Palette.COAL_BLOCK,
			Palette.BLACKSTONE,
			Palette.SMOOTH_BASALT
		);
	}

	/** Build the deterministic 8-phase lunar gallery placed west (-X) of the Moon. */
	public static MoonPhasesStructure forMoon(int planetHalfExtent, MaterialPalette palette) {
		if (palette == null) {
			throw new IllegalArgumentException("palette is required");
		}
		if (planetHalfExtent < 1) {
			throw new IllegalArgumentException("planetHalfExtent must be >= 1: " + planetHalfExtent);
		}
		return new MoonPhasesStructure(planetHalfExtent, palette);
	}

	public List<PhaseStructure> phases() {
		return phases;
	}

	public int centerX() {
		return centerX;
	}

	public int centerY() {
		return centerY;
	}

	public int centerZ() {
		return centerZ;
	}

	public int minX() {
		return minX;
	}

	public int maxX() {
		return maxX;
	}

	public int minY() {
		return minY;
	}

	public int maxY() {
		return maxY;
	}

	public int minZ() {
		return minZ;
	}

	public int maxZ() {
		return maxZ;
	}

	public boolean contains(int x, int y, int z) {
		return x >= minX && x <= maxX
			&& y >= minY && y <= maxY
			&& z >= minZ && z <= maxZ;
	}

	/** Palette index (1-based) at world block {@code (x, y, z)}, or {@code 0} (air) outside. */
	public int voxelAt(int x, int y, int z) {
		if (!contains(x, y, z)) {
			return 0;
		}
		for (PhaseStructure p : phases) {
			if (p.contains(x, y, z)) {
				return samplePhase(p, x, y, z);
			}
		}
		return 0;
	}

	private int samplePhase(PhaseStructure p, int x, int y, int z) {
		int dx = x - p.centerX();
		int dy = y - p.centerY();
		int dz = z - p.centerZ();

		int distSq = dx * dx + dy * dy + dz * dz;
		if (distSq <= SPHERE_RADIUS_LIMIT_SQ) {
			if (dx == 0 && dy == 0 && dz == 0) {
				return coreBlock;
			}
			double invDist = 1.0 / Math.sqrt(distSq);
			double nx = dx * invDist;
			double ny = dy * invDist;
			double nz = dz * invDist;

			double albedo = SurfacePainter.sphereFbm(nx, ny, nz, 2.6, 3, LUNAR_ALBEDO_SEED);
			double dot = nx * p.phase().sunDirX() + nz * p.phase().sunDirZ();

			if (dot > TERMINATOR_HALF_WIDTH) {
				if (albedo < MARE_THRESHOLD) {
					double mareT = SurfacePainter.clamp01((albedo - 0.24) / (MARE_THRESHOLD - 0.24));
					return sunlitMareRamp.sampleDithered(mareT, 0.25, dx, dy, dz, LUNAR_ALBEDO_SEED ^ 0x51A7);
				}
				double highlandT = SurfacePainter.clamp01(
					((albedo - MARE_THRESHOLD) / 0.36) * 0.70 + ((dot - TERMINATOR_HALF_WIDTH) / 0.94) * 0.30
				);
				return sunlitHighlandRamp.sampleDithered(highlandT, 0.28, dx, dy, dz, LUNAR_ALBEDO_SEED ^ 0x4164);
			}
			if (dot >= -TERMINATOR_HALF_WIDTH) {
				double termT = SurfacePainter.clamp01(
					((dot + TERMINATOR_HALF_WIDTH) / (2.0 * TERMINATOR_HALF_WIDTH)) * 0.65 + (albedo - 0.30) * 0.50
				);
				return terminatorRamp.sampleDithered(termT, 0.25, dx, dy, dz, LUNAR_ALBEDO_SEED ^ 0x7E2A);
			}
			double nightT = SurfacePainter.clamp01((albedo - 0.30) * 0.80 + (dot + 1.0) * 0.25);
			return nightRamp.sampleDithered(nightT, 0.25, dx, dy, dz, LUNAR_ALBEDO_SEED ^ 0x0A16);
		}

		if (y == p.minY() && Math.abs(dx) <= PLINTH_HALF_WIDTH && Math.abs(dz) <= PLINTH_HALF_WIDTH) {
			boolean corner = Math.abs(dx) == PLINTH_HALF_WIDTH && Math.abs(dz) == PLINTH_HALF_WIDTH;
			return corner ? beaconBlock : frameBlock;
		}
		return 0;
	}
}
