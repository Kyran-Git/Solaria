package net.kyrangit.solaria.dimension;

import com.mojang.math.Transformation;
import com.mojang.serialization.Codec;
import net.fabricmc.fabric.api.attachment.v1.AttachmentRegistry;
import net.fabricmc.fabric.api.attachment.v1.AttachmentType;
import net.kyrangit.solaria.SolariaMod;
import net.kyrangit.solaria.blueprint.MoonPhasesStructure;
import net.kyrangit.solaria.blueprint.MoonPhasesStructure.Phase;
import net.kyrangit.solaria.blueprint.MoonPhasesStructure.PhaseStructure;
import net.minecraft.ChatFormatting;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.MutableComponent;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.util.Brightness;
import net.minecraft.world.entity.Display;
import net.minecraft.world.entity.EntityType;
import org.joml.Vector3f;

/**
 * Spawns persistent floating {@link Display.TextDisplay} callouts along the +X viewing side of the
 * Moon's standalone 8-phase {@link MoonPhasesStructure} gallery once per dimension.
 */
public final class MoonPhaseLabels {

	private static final float LABEL_X_OFFSET = 2.5f;

	private MoonPhaseLabels() {
	}

	/**
	 * Lazy holder so attachment registration only loads inside Fabric's mixin runtime,
	 * keeping headless blueprint/generator unit tests safe.
	 */
	public static final class Attachment {
		public static final AttachmentType<Boolean> SPAWNED = AttachmentRegistry.create(
			SolariaMod.id("moon_phase_labels_v1"), b -> b.persistent(Codec.BOOL));

		private Attachment() {
		}
	}

	/** Classloads {@link Attachment} during mod initialization. */
	public static void register() {
		var unused = Attachment.SPAWNED;
	}

	/**
	 * Spawns a gallery header and 8 per-phase floating labels on the +X viewing side of the
	 * Moon phases gallery if this dimension has not received them yet.
	 */
	public static void ensureLabels(ServerLevel level, PlanetChunkGenerator generator) {
		if (level == null || generator == null) {
			return;
		}
		MoonPhasesStructure structure = generator.moonPhasesStructure();
		if (structure == null || level.getAttachedOrElse(Attachment.SPAWNED, false)) {
			return;
		}

		double headerX = structure.maxX() + LABEL_X_OFFSET;
		double headerY = structure.maxY() + 6.5;
		double headerZ = structure.centerZ() + 0.5;
		MutableComponent header = Component.literal("Moon Phases")
			.withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD)
			.append(Component.literal("\n8 Major Phases (viewed looking West)")
				.withStyle(ChatFormatting.WHITE))
			.append(Component.literal("\nWaxing: right half grows • Waning: left half shrinks")
				.withStyle(ChatFormatting.GRAY, ChatFormatting.ITALIC));
		spawnTextDisplay(level, headerX, headerY, headerZ,
			header, 260, 0xB80B101B, 3.0f, 4.0f);

		for (PhaseStructure phase : structure.phases()) {
			Phase info = phase.phase();
			double lx = phase.maxX() + LABEL_X_OFFSET;
			double ly = phase.centerY() + phase.radius() + 3.0;
			double lz = phase.centerZ() + 0.5;
			MutableComponent body = Component.literal(info.order() + ". " + info.displayName())
				.withStyle(ChatFormatting.GOLD, ChatFormatting.BOLD)
				.append(Component.literal(" (" + info.illuminationLabel() + ")")
					.withStyle(ChatFormatting.AQUA))
				.append(Component.literal("\n" + info.description())
					.withStyle(ChatFormatting.GRAY));
			spawnTextDisplay(level, lx, ly, lz,
				body, 220, 0xA00D1320, 2.0f, 3.0f);
		}

		level.setAttached(Attachment.SPAWNED, true);
	}

	private static void spawnTextDisplay(
		ServerLevel level,
		double x,
		double y,
		double z,
		Component text,
		int lineWidth,
		int backgroundColor,
		float scale,
		float viewRange
	) {
		// Force-load each label's chunk before adding entities since the 8-phase gallery spans ~14 chunks along Z.
		level.getChunk(((int) Math.floor(x)) >> 4, ((int) Math.floor(z)) >> 4);
		Display.TextDisplay display = new Display.TextDisplay(EntityType.TEXT_DISPLAY, level);
		display.setPos(x, y, z);
		display.setText(text);
		display.setLineWidth(lineWidth);
		display.setBackgroundColor(backgroundColor);
		display.setFlags(Display.TextDisplay.FLAG_SHADOW);
		display.setBillboardConstraints(Display.BillboardConstraints.VERTICAL);
		display.setBrightnessOverride(Brightness.FULL_BRIGHT);
		display.setTransformation(new Transformation(null, null, new Vector3f(scale, scale, scale), null));
		display.setViewRange(viewRange);
		display.setInvulnerable(true);
		display.setNoGravity(true);
		level.addFreshEntity(display);
	}
}
