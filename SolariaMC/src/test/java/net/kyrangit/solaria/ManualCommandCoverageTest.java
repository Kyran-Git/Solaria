package net.kyrangit.solaria;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.tree.CommandNode;
import com.mojang.brigadier.tree.LiteralCommandNode;
import net.fabricmc.fabric.api.client.command.v2.FabricClientCommandSource;
import net.kyrangit.solaria.blueprint.AstronomyClass;
import net.kyrangit.solaria.client.SolariaClient;
import net.kyrangit.solaria.command.SolariaCommands;
import net.kyrangit.solaria.config.ConfigManager;
import net.kyrangit.solaria.intro.IntroHub;
import net.kyrangit.solaria.manual.ManualCatalog;
import net.kyrangit.solaria.manual.ManualCatalog.ConfirmPolicy;
import net.kyrangit.solaria.manual.ManualCatalog.Entry;
import net.kyrangit.solaria.manual.ManualCatalog.ExecutionKind;
import net.kyrangit.solaria.manual.ManualCatalog.PickerKind;
import net.kyrangit.solaria.manual.ManualCatalog.Tab;
import net.kyrangit.solaria.manual.ManualStateModel;
import net.kyrangit.solaria.manual.ManualStateModel.HowToPlayStep;
import net.kyrangit.solaria.quiz.QuizServer;
import net.minecraft.SharedConstants;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.server.Bootstrap;

import java.io.IOException;
import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/**
 * Verifies 100% bidirectional command coverage between the real registered server {@code /solaria}
 * and client ({@code /solariascan}, {@code /solariatraining}) Brigadier command trees and
 * {@link ManualCatalog}, catalog invariants, and {@code en_us.json} language key coverage for
 * {@link ManualCatalog} and {@link ManualStateModel}.
 */
public final class ManualCommandCoverageTest {
	private static final Path EN_US_LANG_PATH = Path.of("src", "main", "resources", "assets", "solariamod", "lang", "en_us.json");

	private static int assertions;

	public static void main(String[] args) throws IOException, IllegalAccessException {
		SharedConstants.tryDetectVersion();
		Bootstrap.bootStrap();

		CommandDispatcher<CommandSourceStack> dispatcher = new CommandDispatcher<>();
		// Never calls reload(); no file is created or read.
		ConfigManager config = new ConfigManager(Path.of("build", "manual-command-coverage-unused.json"));
		SolariaCommands.register(dispatcher, config);
		IntroHub.registerCommands(dispatcher, config);
		QuizServer.registerCommands(dispatcher);

		Set<String> registeredServerPaths = collectExecutablePaths(dispatcher.getRoot());
		check(!registeredServerPaths.isEmpty(), "registered server command tree must not be empty");
		check(registeredServerPaths.contains("solaria"), "root /solaria command must be registered");
		check(registeredServerPaths.contains("solaria intro"), "root /solaria intro command must be registered");
		check(registeredServerPaths.contains("solaria quiz"), "/solaria quiz command must be registered");
		check(registeredServerPaths.contains("solaria intro enroll"), "/solaria intro enroll command must be registered");
		check(registeredServerPaths.contains("solaria intro unlock"), "/solaria intro unlock command must be registered");

		CommandDispatcher<FabricClientCommandSource> clientDispatcher = new CommandDispatcher<>();
		SolariaClient.registerClientCommands(clientDispatcher);
		Set<String> registeredClientPaths = collectExecutablePaths(clientDispatcher.getRoot());
		check(!registeredClientPaths.isEmpty(), "registered client command tree must not be empty");
		check(registeredClientPaths.contains("solariascan"), "/solariascan client command must be registered");
		check(registeredClientPaths.contains("solariatraining show"), "/solariatraining show client command must be registered");
		check(registeredClientPaths.contains("solariatraining hide"), "/solariatraining hide client command must be registered");

		Set<String> catalogServerPaths = new TreeSet<>();
		Set<String> catalogClientPaths = new TreeSet<>();
		for (Entry entry : ManualCatalog.entries()) {
			if (entry.executionKind() == ExecutionKind.SERVER_COMMAND) {
				catalogServerPaths.addAll(entry.canonicalPaths());
			} else {
				catalogClientPaths.addAll(entry.canonicalPaths());
			}
		}

		// Bidirectional diff: catches both undocumented commands and stale manual entries.
		Set<String> missingFromManual = new TreeSet<>(registeredServerPaths);
		missingFromManual.removeAll(catalogServerPaths);
		Set<String> staleInManual = new TreeSet<>(catalogServerPaths);
		staleInManual.removeAll(registeredServerPaths);

		if (!missingFromManual.isEmpty() || !staleInManual.isEmpty()) {
			throw new AssertionError(
				"ManualCatalog server command drift detected!\n"
					+ "  Missing from ManualCatalog (registered but uncovered): " + missingFromManual + "\n"
					+ "  Stale in ManualCatalog (documented but not registered): " + staleInManual + "\n"
					+ "  Registered: " + registeredServerPaths + "\n"
					+ "  Catalog server: " + catalogServerPaths
			);
		}
		assertions += 2;

		// Ensure coveredCommandPaths() equals union of server + client canonical paths.
		Set<String> covered = ManualCatalog.coveredCommandPaths();
		Set<String> union = new TreeSet<>();
		union.addAll(catalogServerPaths);
		union.addAll(catalogClientPaths);
		check(covered.equals(union),
			"ManualCatalog.coveredCommandPaths() mismatch: covered=" + covered + " vs union=" + union);

		// Bidirectional diff against live registered client Brigadier commands.
		Set<String> missingClient = new TreeSet<>(registeredClientPaths);
		missingClient.removeAll(catalogClientPaths);
		Set<String> staleClient = new TreeSet<>(catalogClientPaths);
		staleClient.removeAll(registeredClientPaths);
		if (!missingClient.isEmpty() || !staleClient.isEmpty()) {
			throw new AssertionError(
				"ManualCatalog client command drift detected!\n"
					+ "  Missing from ManualCatalog (registered but uncovered): " + missingClient + "\n"
					+ "  Stale in ManualCatalog (documented but not registered): " + staleClient + "\n"
					+ "  Registered client: " + registeredClientPaths + "\n"
					+ "  Catalog client: " + catalogClientPaths
			);
		}
		assertions += 2;

		Set<String> missingClientCovered = new TreeSet<>(registeredClientPaths);
		missingClientCovered.removeAll(covered);
		check(missingClientCovered.isEmpty(),
			"ManualCatalog.coveredCommandPaths() missing registered client commands: " + missingClientCovered);

		// Verify every catalog entry's keys, paths, tab partitions, and buildCommand outputs.
		verifyCatalogEntries();
		verifyBodiesAndTabs();

		// Verify every lang key referenced by ManualCatalog and ManualStateModel exists in en_us.json.
		int langKeyCount = verifyEnUsLangKeys();

		System.out.println("Manual command coverage check (synthetic): "
			+ assertions + " assertions passed ("
			+ registeredServerPaths.size() + " server paths, "
			+ registeredClientPaths.size() + " client paths, "
			+ ManualCatalog.entries().size() + " entries, "
			+ langKeyCount + " en_us keys).");
	}

	private static <S> Set<String> collectExecutablePaths(CommandNode<S> root) {
		Set<String> paths = new TreeSet<>();
		walk(root, List.of(), paths);
		return paths;
	}

	private static <S> void walk(CommandNode<S> node, List<String> literals, Set<String> paths) {
		for (CommandNode<S> child : node.getChildren()) {
			List<String> nextLiterals = literals;
			if (child instanceof LiteralCommandNode<S> literal) {
				nextLiterals = new ArrayList<>(literals);
				nextLiterals.add(literal.getLiteral());
			}
			if (child.getCommand() != null) {
				check(!nextLiterals.isEmpty(), "executable node has literal prefix: " + child.getName());
				paths.add(String.join(" ", nextLiterals));
			}
			walk(child, nextLiterals, paths);
		}
	}

	private static void verifyCatalogEntries() {
		Set<String> seenIds = new LinkedHashSet<>();
		for (Entry entry : ManualCatalog.entries()) {
			check(seenIds.add(entry.id()), "unique catalog id: " + entry.id());
			check(ManualCatalog.byId(entry.id()) == entry, "byId round-trip for " + entry.id());

			checkNonEmpty(entry.labelKey(), entry.id() + " labelKey");
			checkNonEmpty(entry.descKey(), entry.id() + " descKey");
			check(entry.labelKey().equals("solaria.manual.cmd." + entry.id() + ".label"),
				entry.id() + " labelKey convention");
			check(entry.descKey().equals("solaria.manual.cmd." + entry.id() + ".desc"),
				entry.id() + " descKey convention");

			if (entry.confirmPolicy() == ConfirmPolicy.NONE) {
				check(entry.confirmKey() == null, entry.id() + " has null confirmKey when policy is NONE");
			} else {
				checkNonEmpty(entry.confirmKey(), entry.id() + " confirmKey");
				check(entry.confirmKey().equals("solaria.manual.cmd." + entry.id() + ".confirm"),
					entry.id() + " confirmKey convention");
			}

			checkNonEmpty(entry.displayCommand(), entry.id() + " displayCommand");
			check(entry.displayCommand().startsWith("/"), entry.id() + " displayCommand starts with '/'");
			checkNonEmpty(entry.commandPrefix(), entry.id() + " commandPrefix");
			check(!entry.commandPrefix().startsWith("/"), entry.id() + " commandPrefix has no leading '/'");
			check(entry.commandPrefix().equals(entry.commandPrefix().trim()),
				entry.id() + " commandPrefix is trimmed");

			for (String path : entry.canonicalPaths()) {
				checkNonEmpty(path, entry.id() + " canonicalPath");
				check(!path.startsWith("/"), entry.id() + " canonicalPath has no leading '/': " + path);
				check(path.equals(path.trim()), entry.id() + " canonicalPath is trimmed: " + path);
			}

			verifyBuildCommand(entry);
		}
		check(ManualCatalog.byId("does_not_exist") == null, "byId returns null for unknown id");
		check(ManualCatalog.byId(null) == null, "byId returns null for null id");
	}

	private static void verifyBuildCommand(Entry entry) {
		if (entry.pickerKind() == PickerKind.NONE) {
			String a = entry.buildCommand(null);
			String b = entry.buildCommand("");
			String c = entry.buildCommand("ignored");
			check(a.equals(entry.commandPrefix()) && b.equals(entry.commandPrefix()) && c.equals(entry.commandPrefix()),
				entry.id() + " NONE buildCommand ignores args and returns prefix");
			check(!a.startsWith("/"), entry.id() + " NONE buildCommand has no leading '/'");
			return;
		}

		String sampleArg = entry.pickerKind() == PickerKind.BODY ? "earth" : "Steve";
		String built = entry.buildCommand(sampleArg);
		check(built.equals(entry.commandPrefix() + " " + sampleArg),
			entry.id() + " buildCommand appends arg: " + built);
		check(!built.startsWith("/"), entry.id() + " buildCommand has no leading '/'");
		String trimmed = entry.buildCommand("  " + sampleArg + "  ");
		check(trimmed.equals(built), entry.id() + " buildCommand trims arg");

		if (entry.argumentOptional()) {
			check(entry.buildCommand(null).equals(entry.commandPrefix()),
				entry.id() + " optional arg allows null");
			check(entry.buildCommand("").equals(entry.commandPrefix()),
				entry.id() + " optional arg allows empty");
			check(entry.buildCommand("   ").equals(entry.commandPrefix()),
				entry.id() + " optional arg allows blank");
		} else {
			checkThrows(IllegalArgumentException.class, () -> entry.buildCommand(null),
				entry.id() + " required arg rejects null");
			checkThrows(IllegalArgumentException.class, () -> entry.buildCommand(""),
				entry.id() + " required arg rejects empty");
			checkThrows(IllegalArgumentException.class, () -> entry.buildCommand("   "),
				entry.id() + " required arg rejects blank");
		}
		checkThrows(IllegalArgumentException.class, () -> entry.buildCommand("bad\narg"),
			entry.id() + " rejects newline injection");
		checkThrows(IllegalArgumentException.class, () -> entry.buildCommand("bad\rarg"),
			entry.id() + " rejects carriage return injection");
	}

	private static void verifyBodiesAndTabs() {
		List<Entry> commandTab = ManualCatalog.entriesFor(Tab.COMMANDS);
		List<Entry> teacherTab = ManualCatalog.entriesFor(Tab.TEACHER);
		check(!commandTab.isEmpty(), "COMMANDS tab is non-empty");
		check(!teacherTab.isEmpty(), "TEACHER tab is non-empty");
		check(commandTab.stream().allMatch(e -> e.tab() == Tab.COMMANDS), "COMMANDS tab contains only COMMANDS entries");
		check(teacherTab.stream().allMatch(e -> e.tab() == Tab.TEACHER), "TEACHER tab contains only TEACHER entries");
		check(commandTab.size() + teacherTab.size() == ManualCatalog.entries().size(),
			"tabs partition ManualCatalog.entries()");

		Set<AstronomyClass> bodySet = EnumSet.copyOf(ManualCatalog.bodies());
		check(ManualCatalog.bodies().size() == 10 && bodySet.size() == 10,
			"ManualCatalog.bodies() contains all 10 unique AstronomyClass values");
		for (AstronomyClass body : AstronomyClass.values()) {
			check(!body.id().equalsIgnoreCase("pluto"), "no Pluto in AstronomyClass");
		}
	}

	private static int verifyEnUsLangKeys() throws IOException, IllegalAccessException {
		check(Files.isRegularFile(EN_US_LANG_PATH), "en_us.json exists at " + EN_US_LANG_PATH);
		JsonElement parsed = JsonParser.parseString(Files.readString(EN_US_LANG_PATH, StandardCharsets.UTF_8));
		check(parsed.isJsonObject(), "en_us.json root is a JSON object");
		JsonObject lang = parsed.getAsJsonObject();

		int checked = 0;
		for (Entry entry : ManualCatalog.entries()) {
			checkLangKey(lang, entry.labelKey(), "ManualCatalog." + entry.id() + ".labelKey");
			checked++;
			checkLangKey(lang, entry.descKey(), "ManualCatalog." + entry.id() + ".descKey");
			checked++;
			if (entry.confirmKey() != null) {
				checkLangKey(lang, entry.confirmKey(), "ManualCatalog." + entry.id() + ".confirmKey");
				checked++;
			}
		}

		int lockCount = 0;
		int nextCount = 0;
		for (Field field : ManualStateModel.class.getDeclaredFields()) {
			int mods = field.getModifiers();
			if (!Modifier.isPublic(mods) || !Modifier.isStatic(mods) || !Modifier.isFinal(mods)
				|| field.getType() != String.class) {
				continue;
			}
			String name = field.getName();
			if (name.startsWith("LOCK_")) {
				checkLangKey(lang, (String) field.get(null), "ManualStateModel." + name);
				lockCount++;
				checked++;
			} else if (name.startsWith("NEXT_")) {
				checkLangKey(lang, (String) field.get(null), "ManualStateModel." + name);
				nextCount++;
				checked++;
			}
		}
		check(lockCount >= 5, "expected at least 5 LOCK_* keys in ManualStateModel, found " + lockCount);
		check(nextCount >= 10, "expected at least 10 NEXT_* keys in ManualStateModel, found " + nextCount);

		for (HowToPlayStep step : HowToPlayStep.values()) {
			checkLangKey(lang, step.titleKey(), "HowToPlayStep." + step.name() + ".titleKey");
			checked++;
			checkLangKey(lang, step.descKey(), "HowToPlayStep." + step.name() + ".descKey");
			checked++;
		}
		return checked;
	}

	private static void checkLangKey(JsonObject lang, String key, String source) {
		check(key != null && !key.isBlank(), source + " must be non-blank");
		JsonElement value = lang.get(key);
		check(value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isString(),
			"en_us.json missing string key '" + key + "' referenced by " + source);
		check(!value.getAsString().isBlank(),
			"en_us.json key '" + key + "' referenced by " + source + " must not be blank");
	}

	private static void checkNonEmpty(String value, String label) {
		check(value != null && !value.isBlank(), label + " must be non-empty");
	}

	private static void checkThrows(Class<? extends Throwable> expected, Runnable action, String label) {
		try {
			action.run();
		} catch (Throwable t) {
			if (expected.isInstance(t)) {
				assertions++;
				return;
			}
			throw new AssertionError("Manual command coverage check failed: " + label
				+ " threw " + t.getClass().getSimpleName() + " instead of " + expected.getSimpleName(), t);
		}
		throw new AssertionError("Manual command coverage check failed: " + label + " did not throw " + expected.getSimpleName());
	}

	private static void check(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError("Manual command coverage check failed: " + message);
		}
		assertions++;
	}
}
