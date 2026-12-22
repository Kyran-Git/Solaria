package net.kyrangit.solaria.client.manual;

import java.util.Optional;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;

/**
 * Optional runtime bridge to Oracle Index (in-game wiki) with zero compile-time dependency.
 */
public final class OracleIndexBridge {
	private static final String MOD_ID = "oracle_index";
	private static final String WIKI_KEY_NAME = "key.oracle_index.open";
	private static final String FALLBACK_KEY = "H";

	private OracleIndexBridge() {
	}

	public static boolean isInstalled() {
		return FabricLoader.getInstance().isModLoaded(MOD_ID);
	}

	/**
	 * Returns the localized display name of Oracle Index's open-wiki keybind when Oracle Index
	 * is installed (falling back to {@code "H"} if the mapping isn't registered yet), or
	 * {@link Optional#empty()} when Oracle Index is not installed.
	 */
	public static Optional<String> wikiKeyDisplayName(Minecraft client) {
		if (!isInstalled()) {
			return Optional.empty();
		}
		if (client != null && client.options != null && client.options.keyMappings != null) {
			for (KeyMapping mapping : client.options.keyMappings) {
				if (mapping != null && WIKI_KEY_NAME.equals(mapping.getName())) {
					String label = mapping.getTranslatedKeyMessage().getString();
					if (label != null && !label.isBlank()) {
						return Optional.of(label);
					}
				}
			}
		}
		return Optional.of(FALLBACK_KEY);
	}
}
