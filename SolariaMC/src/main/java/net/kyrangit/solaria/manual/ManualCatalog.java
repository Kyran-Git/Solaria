package net.kyrangit.solaria.manual;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import net.kyrangit.solaria.blueprint.AstronomyClass;

/**
 * Pure single source of truth for every executable command surfaced in the Solaria Manual.
 *
 * <p>Has zero Minecraft client/server runtime dependencies so headless tests can verify
 * 100% command coverage against live Brigadier dispatchers.
 */
public final class ManualCatalog {
	public enum Tab {
		COMMANDS,
		TEACHER
	}

	public enum ExecutionKind {
		SERVER_COMMAND,
		CLIENT_ACTION
	}

	public enum PickerKind {
		NONE,
		BODY,
		PLAYER
	}

	public enum ConfirmPolicy {
		NONE,
		ALWAYS,
		JOIN_IF_WOULD_LOCK
	}

	public record Entry(
		String id,
		Tab tab,
		ExecutionKind executionKind,
		PickerKind pickerKind,
		boolean argumentOptional,
		ConfirmPolicy confirmPolicy,
		boolean closeOnRun,
		String displayCommand,
		String commandPrefix,
		List<String> canonicalPaths
	) {
		public Entry {
			Objects.requireNonNull(id, "id");
			Objects.requireNonNull(tab, "tab");
			Objects.requireNonNull(executionKind, "executionKind");
			Objects.requireNonNull(pickerKind, "pickerKind");
			Objects.requireNonNull(confirmPolicy, "confirmPolicy");
			Objects.requireNonNull(displayCommand, "displayCommand");
			Objects.requireNonNull(commandPrefix, "commandPrefix");
			canonicalPaths = List.copyOf(Objects.requireNonNull(canonicalPaths, "canonicalPaths"));
			if (id.isBlank()) throw new IllegalArgumentException("id must not be blank");
			if (canonicalPaths.isEmpty()) throw new IllegalArgumentException("canonicalPaths must not be empty");
		}

		public String labelKey() {
			return "solaria.manual.cmd." + id + ".label";
		}

		public String descKey() {
			return "solaria.manual.cmd." + id + ".desc";
		}

		public String confirmKey() {
			return confirmPolicy == ConfirmPolicy.NONE ? null : "solaria.manual.cmd." + id + ".confirm";
		}

		/**
		 * Builds the executable command string without a leading slash.
		 *
		 * @param arg optional argument value (body id or player name); ignored when {@link #pickerKind()} is {@link PickerKind#NONE}
		 */
		public String buildCommand(String arg) {
			if (pickerKind == PickerKind.NONE) {
				return commandPrefix;
			}
			String trimmed = arg == null ? "" : arg.trim();
			if (trimmed.isEmpty()) {
				if (argumentOptional) {
					return commandPrefix;
				}
				throw new IllegalArgumentException("Command '" + id + "' requires a " + pickerKind + " argument.");
			}
			if (trimmed.indexOf('\n') >= 0 || trimmed.indexOf('\r') >= 0) {
				throw new IllegalArgumentException("Command argument must be single-line.");
			}
			return commandPrefix + " " + trimmed;
		}
	}

	// Student tab (Tab.COMMANDS)
	public static final Entry INTRO_STATUS = new Entry(
		"intro_status", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria intro status", "solaria intro status",
		List.of("solaria intro status", "solaria intro")
	);
	public static final Entry INTRO_CHART = new Entry(
		"intro_chart", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria intro chart", "solaria intro chart",
		List.of("solaria intro chart")
	);
	public static final Entry INTRO_JOIN = new Entry(
		"intro_join", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.JOIN_IF_WOULD_LOCK, true, "/solaria intro join", "solaria intro join",
		List.of("solaria intro join")
	);
	public static final Entry INTRO_LEAVE = new Entry(
		"intro_leave", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, true, "/solaria intro leave", "solaria intro leave",
		List.of("solaria intro leave")
	);
	public static final Entry INTRO_SCANNER = new Entry(
		"intro_scanner", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria intro scanner", "solaria intro scanner",
		List.of("solaria intro scanner")
	);
	public static final Entry QUIZ = new Entry(
		"quiz", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.BODY, false,
		ConfirmPolicy.NONE, true, "/solaria quiz <body>", "solaria quiz",
		List.of("solaria quiz")
	);
	public static final Entry RETURN = new Entry(
		"return", Tab.COMMANDS, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, true, "/solaria return", "solaria return",
		List.of("solaria return")
	);
	public static final Entry SCANNER_MENU = new Entry(
		"scanner_menu", Tab.COMMANDS, ExecutionKind.CLIENT_ACTION, PickerKind.NONE, false,
		ConfirmPolicy.NONE, true, "/solariascan", "solariascan",
		List.of("solariascan")
	);
	public static final Entry TRAINING_SHOW = new Entry(
		"training_show", Tab.COMMANDS, ExecutionKind.CLIENT_ACTION, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solariatraining show", "solariatraining show",
		List.of("solariatraining show")
	);
	public static final Entry TRAINING_HIDE = new Entry(
		"training_hide", Tab.COMMANDS, ExecutionKind.CLIENT_ACTION, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solariatraining hide", "solariatraining hide",
		List.of("solariatraining hide")
	);

	// Teacher tab (Tab.TEACHER)
	public static final Entry STATUS = new Entry(
		"status", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria status", "solaria status",
		List.of("solaria status", "solaria")
	);
	public static final Entry SERVICE_HEALTH = new Entry(
		"service_health", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria service health", "solaria service health",
		List.of("solaria service health")
	);
	public static final Entry CONFIG_RELOAD = new Entry(
		"config_reload", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria config reload", "solaria config reload",
		List.of("solaria config reload")
	);
	public static final Entry VISIT = new Entry(
		"visit", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.BODY, false,
		ConfirmPolicy.NONE, true, "/solaria visit <planet>", "solaria visit",
		List.of("solaria visit")
	);
	public static final Entry INTRO_ENABLE = new Entry(
		"intro_enable", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.NONE, false, "/solaria intro enable", "solaria intro enable",
		List.of("solaria intro enable")
	);
	public static final Entry INTRO_DISABLE = new Entry(
		"intro_disable", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.ALWAYS, false, "/solaria intro disable", "solaria intro disable",
		List.of("solaria intro disable")
	);
	public static final Entry INTRO_REBUILD = new Entry(
		"intro_rebuild", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.NONE, false,
		ConfirmPolicy.ALWAYS, false, "/solaria intro rebuild", "solaria intro rebuild",
		List.of("solaria intro rebuild")
	);
	public static final Entry INTRO_ENROLL = new Entry(
		"intro_enroll", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.PLAYER, false,
		ConfirmPolicy.ALWAYS, false, "/solaria intro enroll <players>", "solaria intro enroll",
		List.of("solaria intro enroll")
	);
	public static final Entry INTRO_UNLOCK = new Entry(
		"intro_unlock", Tab.TEACHER, ExecutionKind.SERVER_COMMAND, PickerKind.PLAYER, true,
		ConfirmPolicy.ALWAYS, false, "/solaria intro unlock [players]", "solaria intro unlock",
		List.of("solaria intro unlock")
	);

	private static final List<Entry> ALL_ENTRIES = List.of(
		INTRO_STATUS,
		INTRO_CHART,
		INTRO_JOIN,
		INTRO_LEAVE,
		INTRO_SCANNER,
		QUIZ,
		RETURN,
		SCANNER_MENU,
		TRAINING_SHOW,
		TRAINING_HIDE,
		STATUS,
		SERVICE_HEALTH,
		CONFIG_RELOAD,
		VISIT,
		INTRO_ENABLE,
		INTRO_DISABLE,
		INTRO_REBUILD,
		INTRO_ENROLL,
		INTRO_UNLOCK
	);

	private static final List<Entry> COMMAND_ENTRIES = ALL_ENTRIES.stream()
		.filter(e -> e.tab() == Tab.COMMANDS)
		.toList();

	private static final List<Entry> TEACHER_ENTRIES = ALL_ENTRIES.stream()
		.filter(e -> e.tab() == Tab.TEACHER)
		.toList();

	private static final Map<String, Entry> BY_ID;
	private static final Set<String> COVERED_PATHS;

	static {
		Map<String, Entry> byId = new LinkedHashMap<>();
		Set<String> paths = new LinkedHashSet<>();
		for (Entry entry : ALL_ENTRIES) {
			if (byId.put(entry.id(), entry) != null) {
				throw new IllegalStateException("Duplicate manual catalog id: " + entry.id());
			}
			paths.addAll(entry.canonicalPaths());
		}
		BY_ID = Collections.unmodifiableMap(byId);
		COVERED_PATHS = Collections.unmodifiableSet(paths);
	}

	private ManualCatalog() {
	}

	public static List<Entry> entries() {
		return ALL_ENTRIES;
	}

	public static List<Entry> entriesFor(Tab tab) {
		Objects.requireNonNull(tab, "tab");
		return tab == Tab.COMMANDS ? COMMAND_ENTRIES : TEACHER_ENTRIES;
	}

	public static Entry byId(String id) {
		return id == null ? null : BY_ID.get(id);
	}

	/** Normalized space-separated command paths (without leading slash), including aliases. */
	public static Set<String> coveredCommandPaths() {
		return COVERED_PATHS;
	}

	public static List<AstronomyClass> bodies() {
		return List.of(AstronomyClass.values());
	}
}
