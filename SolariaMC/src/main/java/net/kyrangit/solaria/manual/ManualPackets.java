package net.kyrangit.solaria.manual;

import net.fabricmc.fabric.api.networking.v1.PayloadTypeRegistry;
import net.kyrangit.solaria.SolariaMod;
import net.kyrangit.solaria.intro.StarChart;
import net.minecraft.network.RegistryFriendlyByteBuf;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;

/**
 * Server-to-client manual state snapshot payload.
 *
 * <p>Strictly S2C: the manual never introduces C2S command-bypass packets; every command
 * still runs through Minecraft's standard command pipeline and host authorization checks.
 */
public final class ManualPackets {
	public static final CustomPacketPayload.Type<State> STATE_TYPE =
		new CustomPacketPayload.Type<>(SolariaMod.id("manual_state"));

	private ManualPackets() {
	}

	public record State(
		boolean teacher,
		int starChartMask,
		int quizzedMask,
		boolean hasReturnAnchor,
		boolean introEnabled,
		boolean lowEffects,
		boolean autoOpen
	) implements CustomPacketPayload {
		public static final Type<State> TYPE = STATE_TYPE;

		public static final StreamCodec<RegistryFriendlyByteBuf, State> CODEC = CustomPacketPayload.codec(
			(p, b) -> {
				b.writeBoolean(p.teacher);
				b.writeVarInt(p.starChartMask);
				b.writeVarInt(p.quizzedMask);
				b.writeBoolean(p.hasReturnAnchor);
				b.writeBoolean(p.introEnabled);
				b.writeBoolean(p.lowEffects);
				b.writeBoolean(p.autoOpen);
			},
			b -> new State(
				b.readBoolean(),
				b.readVarInt(),
				b.readVarInt(),
				b.readBoolean(),
				b.readBoolean(),
				b.readBoolean(),
				b.readBoolean()
			)
		);

		public State {
			starChartMask = starChartMask & StarChart.ALL;
			quizzedMask = quizzedMask & StarChart.ALL;
		}

		@Override
		public Type<State> type() {
			return STATE_TYPE;
		}
	}

	public static void registerTypes() {
		PayloadTypeRegistry.clientboundPlay().register(STATE_TYPE, State.CODEC);
	}
}
