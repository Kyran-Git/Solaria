package net.kyrangit.solaria;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;
import net.fabricmc.loader.api.FabricLoader;

import net.minecraft.resources.Identifier;
import net.kyrangit.solaria.command.SolariaCommands;
import net.kyrangit.solaria.config.ConfigManager;
import net.kyrangit.solaria.item.SolariaItems;
import net.kyrangit.solaria.logging.PrivacyLog;

public class SolariaMod implements ModInitializer {
	public static final String MOD_ID = "solariamod";

	private static ConfigManager config;

	@Override
	public void onInitialize() {
		config = new ConfigManager(FabricLoader.getInstance().getConfigDir().resolve("solariamod.json"));
		ConfigManager.ReloadResult result = config.reload();
		if (!result.success()) {
			PrivacyLog.failure(result.error().reasonCode());
		}
		// Classloads SolariaItems so the scanner item registers before the
		// vanilla item registry is frozen, and wires the Tools and Utilities
		// creative tab entry via Fabric's CreativeModeTabEvents hook.
		SolariaItems.register();
		net.minecraft.core.Registry.register(net.minecraft.core.registries.BuiltInRegistries.CHUNK_GENERATOR,
			id("planet"), net.kyrangit.solaria.dimension.PlanetChunkGenerator.CODEC);
		net.kyrangit.solaria.dimension.LessonReturn.register();
		net.kyrangit.solaria.dimension.InternalStructureLabels.register();
		net.kyrangit.solaria.dimension.MoonPhaseLabels.register();
		net.kyrangit.solaria.intro.IntroHub.install();
		net.kyrangit.solaria.manual.ManualPackets.registerTypes();
		net.kyrangit.solaria.manual.ManualSync.install();
		net.kyrangit.solaria.scan.ScanPackets.register();
		net.kyrangit.solaria.training.TrainingPackets.register();
		new net.kyrangit.solaria.scan.HostScanSessions(config).install();
		new net.kyrangit.solaria.training.HostTrainingPoller(config).install();
		net.kyrangit.solaria.quiz.QuizServer.install(FabricLoader.getInstance().getConfigDir());
		CommandRegistrationCallback.EVENT.register((dispatcher, registryAccess, environment) -> {
			SolariaCommands.register(dispatcher, config);
			net.kyrangit.solaria.intro.IntroHub.registerCommands(dispatcher, config);
			net.kyrangit.solaria.quiz.QuizServer.registerCommands(dispatcher);
		});
	}

	public static ConfigManager config() {
		if (config == null) {
			throw new IllegalStateException("Solaria common initialization has not completed.");
		}
		return config;
	}

	public static Identifier id(String path) {
		return Identifier.fromNamespaceAndPath(MOD_ID, path);
	}
}
