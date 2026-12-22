package net.kyrangit.solaria;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.tree.CommandNode;
import com.mojang.brigadier.tree.LiteralCommandNode;
import net.kyrangit.solaria.blueprint.AstronomyClass;
import net.kyrangit.solaria.command.SolariaCommands;
import net.kyrangit.solaria.config.ConfigManager;
import net.kyrangit.solaria.intro.IntroHub;
import net.kyrangit.solaria.manual.ManualCatalog;
import net.kyrangit.solaria.manual.ManualCatalog.ConfirmPolicy;
import net.kyrangit.solaria.manual.ManualCatalog.Entry;
import net.kyrangit.solaria.manual.ManualCatalog.ExecutionKind;
import net.kyrangit.solaria.manual.ManualCatalog.PickerKind;
import net.kyrangit.solaria.manual.ManualCatalog.Tab;
import net.kyrangit.solaria.quiz.QuizServer;
import net.minecraft.SharedConstants;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.server.Bootstrap;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/**
 * Verifies 100% bidirectional command coverage between the real registered server {@code /solaria}
 * Brigadier command tree and {@link ManualCatalog}, plus client command entries and catalog invariants.
 *
 * <p>NOTE: Client command registration ({@code /solariascan}, {@code /solariatraining show|hide})
 * is currently verified against expected canonical paths; once {@code SolariaClient.registerClientCommands}
 * is exposed, this runner can invoke it directly against a client dispatcher too.
 */
public final class ManualCommandCoverageTest {
	private static final Set<String> EXPECTED_CLIENT_PATHS = Set.of(
		"solariascan",
		"solariatraining show",
		"solariatraining hide"
	);

	private static int assertions;

	public static void main(String[] args) {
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

		// Verify all expected client command paths are present with no stale client entries.
		Set<String> missingClient = new TreeSet<>(EXPECTED_CLIENT_PATHS);
		missingClient.removeAll(catalogClientPaths);
		Set<String> staleClient = new TreeSet<>(catalogClientPaths);
		staleClient.removeAll(EXPECTED_CLIENT_PATHS);
		check(missingClient.isEmpty(), "Missing client commands in ManualCatalog: " + missingClient);
		check(staleClient.isEmpty(), "Unexpected client commands in ManualCatalog: " + staleClient);

		// Verify every catalog entry's keys, paths, tab partitions, and buildCommand outputs.
		verifyCatalogEntries();
		verifyBodiesAndTabs();

		System.out.println("Manual command coverage check (synthetic): "
			+ assertions + " assertions passed ("
			+ registeredServerPaths.size() + " server paths, "
			+ catalogClientPaths.size() + " client paths, "
			+ ManualCatalog.entries().size() + " entries).");
	}

	private static Set<String> collectExecutablePaths(CommandNode<CommandSourceStack> root) {
		Set<String> paths = new TreeSet<>();
		walk(root, List.of(), paths);
		return paths;
	}

	private static void walk(CommandNode<CommandSourceStack> node, List<String> literals, Set<String> paths) {
		for (CommandNode<CommandSourceStack> child : node.getChildren()) {
			List<String> nextLiterals = literals;
			if (child instanceof LiteralCommandNode<CommandSourceStack> literal) {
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
