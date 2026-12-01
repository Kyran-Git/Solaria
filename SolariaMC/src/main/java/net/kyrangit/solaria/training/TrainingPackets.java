package net.kyrangit.solaria.training;

import net.fabricmc.fabric.api.networking.v1.PayloadTypeRegistry;
import net.minecraft.network.RegistryFriendlyByteBuf;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.minecraft.resources.Identifier;

/**
 * Bounded clientbound play payload carrying host-validated training status snapshots.
 * Never carries credentials, paths, or client-supplied telemetry.
 */
public final class TrainingPackets {
	private TrainingPackets() {
	}

	public record Status(
		byte mode,
		String runId,
		String phase,
		int epoch,
		int totalEpochs,
		int progressPercent,
		int accuracyPercent,
		boolean modelReady,
		String summary
	) implements CustomPacketPayload {
		public static final Status HIDDEN = new Status(
			TrainingStatus.Mode.HIDDEN.wireValue(), "", "", 0, 0, 0, -1, false, ""
		);

		public static final Type<Status> TYPE = new Type<>(
			Identifier.fromNamespaceAndPath("solariamod", "training_status_v1")
		);

		public static final StreamCodec<RegistryFriendlyByteBuf, Status> CODEC = CustomPacketPayload.codec(
			(p, b) -> {
				b.writeByte(p.mode);
				b.writeUtf(p.runId, TrainingStatus.MAX_RUN_ID_LENGTH);
				b.writeUtf(p.phase, TrainingStatus.MAX_PHASE_LENGTH);
				b.writeVarInt(p.epoch);
				b.writeVarInt(p.totalEpochs);
				b.writeVarInt(p.progressPercent);
				b.writeVarInt(p.accuracyPercent);
				b.writeBoolean(p.modelReady);
				b.writeUtf(p.summary, TrainingStatus.MAX_SUMMARY_LENGTH);
			},
			b -> new Status(
				b.readByte(),
				b.readUtf(TrainingStatus.MAX_RUN_ID_LENGTH),
				b.readUtf(TrainingStatus.MAX_PHASE_LENGTH),
				b.readVarInt(),
				b.readVarInt(),
				b.readVarInt(),
				b.readVarInt(),
				b.readBoolean(),
				b.readUtf(TrainingStatus.MAX_SUMMARY_LENGTH)
			)
		);

		public Status {
			mode = TrainingStatus.Mode.fromWireValue(mode).wireValue();
			runId = clip(runId, TrainingStatus.MAX_RUN_ID_LENGTH);
			phase = clip(phase, TrainingStatus.MAX_PHASE_LENGTH);
			epoch = Math.max(0, Math.min(TrainingStatus.MAX_EPOCHS, epoch));
			totalEpochs = Math.max(0, Math.min(TrainingStatus.MAX_EPOCHS, totalEpochs));
			progressPercent = Math.max(0, Math.min(100, progressPercent));
			accuracyPercent = Math.max(-1, Math.min(100, accuracyPercent));
			summary = clip(TrainingStatus.sanitizeSummary(summary), TrainingStatus.MAX_SUMMARY_LENGTH);
		}

		public TrainingStatus.Mode parsedMode() {
			return TrainingStatus.Mode.fromWireValue(mode);
		}

		@Override
		public Type<Status> type() {
			return TYPE;
		}

		private static String clip(String value, int maxLen) {
			if (value == null) {
				return "";
			}
			return value.length() <= maxLen ? value : value.substring(0, maxLen);
		}
	}

	public static void register() {
		PayloadTypeRegistry.clientboundPlay().register(Status.TYPE, Status.CODEC);
	}
}
