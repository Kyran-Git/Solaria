package net.kyrangit.solaria.manual;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import net.kyrangit.solaria.blueprint.AstronomyClass;
import net.kyrangit.solaria.intro.OrbitPuzzle;
import net.kyrangit.solaria.intro.StarChart;

/**
 * Pure headless-testable state model for the Solaria Manual UI.
 *
 * <p>Evaluates button enablement, lock tooltips, confirmation prompts, and the
 * How-to-Play progression guide strictly from a {@link Snapshot}.
 */
public final class ManualStateModel {
	public static final String LOCK_TEACHER_ONLY = "solaria.manual.lock.teacher_only";
	public static final String LOCK_NOT_IN_ACADEMY = "solaria.manual.lock.not_in_academy";
	public static final String LOCK_FINISH_ORBIT = "solaria.manual.lock.finish_orbit";
	public static final String LOCK_NO_RETURN_TARGET = "solaria.manual.lock.no_return_target";
	public static final String LOCK_LEAVE_ACADEMY_FIRST = "solaria.manual.lock.leave_academy_first";

	public static final String NEXT_ORBIT_BUILDER = "solaria.manual.next.orbit_builder";
	public static final String NEXT_COLLECT_AND_LEAVE = "solaria.manual.next.collect_and_leave";
	public static final String NEXT_LEAVE_ACADEMY = "solaria.manual.next.leave_academy";
	public static final String NEXT_COLLECT_SCANNER = "solaria.manual.next.collect_scanner";
	public static final String NEXT_WIKI_AND_QUIZ = "solaria.manual.next.wiki_and_quiz";
	public static final String NEXT_RETURN_AND_REPEAT = "solaria.manual.next.return_and_repeat";
	public static final String NEXT_RETURN_COMPLETE = "solaria.manual.next.return_complete";
	public static final String NEXT_DRAW_AND_SCAN = "solaria.manual.next.draw_and_scan";
	public static final String NEXT_EXPLORE_MORE = "solaria.manual.next.explore_more";
	public static final String NEXT_ALL_EXPLORED = "solaria.manual.next.all_explored";

	private ManualStateModel() {
	}

	public record Snapshot(
		boolean enrolled,
		int orbitMask,
		boolean hasScanner,
		boolean inHub,
		String currentPlanetId,
		int starChartMask,
		int quizzedMask,
		boolean hasReturnAnchor,
		boolean teacher,
		boolean introEnabled,
		boolean lowEffects
	) {
		public Snapshot {
			if (currentPlanetId != null) {
				String trimmed = currentPlanetId.trim();
				currentPlanetId = trimmed.isEmpty() ? null : trimmed;
			}
		}

		public boolean puzzleComplete() {
			return OrbitPuzzle.complete(orbitMask);
		}

		public boolean canScan() {
			return !enrolled || puzzleComplete();
		}

		public int starChartCount() {
			return StarChart.count(starChartMask);
		}

		public int quizzedCount() {
			return StarChart.count(quizzedMask);
		}

		public AstronomyClass currentPlanet() {
			return currentPlanetId == null ? null : AstronomyClass.fromId(currentPlanetId);
		}

		public boolean onPlanet() {
			return currentPlanet() != null;
		}

		public boolean isCurrentPlanetQuizzed() {
			AstronomyClass planet = currentPlanet();
			return planet != null && StarChart.visited(quizzedMask, planet);
		}

		public boolean allBodiesExplored() {
			return starChartCount() >= StarChart.TOTAL;
		}

		/** Active Orbit Builder stage (1, 2, or 3), or 0 when all three stages are complete. */
		public int currentOrbitStage() {
			int stage = OrbitPuzzle.stage(orbitMask);
			return stage >= 3 ? 0 : stage + 1;
		}

		public int orbitPlacedCount() {
			return OrbitPuzzle.count(orbitMask);
		}
	}

	public record ButtonState(boolean enabled, String lockTooltipKey, boolean needsConfirmation) {
	}

	public enum HowToPlayStep {
		JOIN_WORLD("join_world"),
		ORBIT_BUILDER("orbit_builder"),
		COLLECT_AND_LEAVE("collect_and_leave"),
		DRAW_ON_PAPER("draw_on_paper"),
		SCAN_AND_SUBMIT("scan_and_submit"),
		TEACHER_REVIEW("teacher_review"),
		BUILD_AND_EXPLORE("build_and_explore"),
		WIKI_AND_QUIZ("wiki_and_quiz"),
		RETURN_AND_REPEAT("return_and_repeat");

		private final String id;

		HowToPlayStep(String id) {
			this.id = id;
		}

		public String id() {
			return id;
		}

		public String titleKey() {
			return "solaria.manual.step." + id + ".title";
		}

		public String descKey() {
			return "solaria.manual.step." + id + ".desc";
		}
	}

	public enum StepStatus {
		DONE,
		CURRENT,
		UPCOMING,
		SKIPPED
	}

	public record StepState(HowToPlayStep step, StepStatus status) {
	}

	public record GuideState(
		List<StepState> steps,
		HowToPlayStep currentStep,
		String nextStepLangKey,
		List<String> nextStepArgs
	) {
		public GuideState {
			steps = List.copyOf(Objects.requireNonNull(steps, "steps"));
			Objects.requireNonNull(currentStep, "currentStep");
			Objects.requireNonNull(nextStepLangKey, "nextStepLangKey");
			nextStepArgs = List.copyOf(Objects.requireNonNull(nextStepArgs, "nextStepArgs"));
		}

		/** Steps that are active/relevant for the player (omitting {@link StepStatus#SKIPPED} steps). */
		public List<StepState> visibleSteps() {
			return steps.stream().filter(step -> step.status() != StepStatus.SKIPPED).toList();
		}
	}

	public static ButtonState evaluateButton(ManualCatalog.Entry entry, Snapshot s) {
		Objects.requireNonNull(entry, "entry");
		Objects.requireNonNull(s, "snapshot");

		if (entry.tab() == ManualCatalog.Tab.TEACHER && !s.teacher()) {
			return new ButtonState(false, LOCK_TEACHER_ONLY, false);
		}

		if (entry.id().equals(ManualCatalog.INTRO_LEAVE.id())) {
			if (!s.inHub()) {
				return new ButtonState(false, LOCK_NOT_IN_ACADEMY, false);
			}
			if (!s.puzzleComplete()) {
				return new ButtonState(false, LOCK_FINISH_ORBIT, false);
			}
			return new ButtonState(true, null, false);
		}

		if (entry.id().equals(ManualCatalog.INTRO_SCANNER.id())) {
			if (!s.puzzleComplete()) {
				return new ButtonState(false, LOCK_FINISH_ORBIT, false);
			}
			return new ButtonState(true, null, false);
		}

		if (entry.id().equals(ManualCatalog.RETURN.id())) {
			if (s.inHub()) {
				if (!s.puzzleComplete()) {
					return new ButtonState(false, LOCK_FINISH_ORBIT, false);
				}
				return new ButtonState(true, null, false);
			}
			if (!s.hasReturnAnchor()) {
				return new ButtonState(false, LOCK_NO_RETURN_TARGET, false);
			}
			return new ButtonState(true, null, false);
		}

		if (entry.id().equals(ManualCatalog.VISIT.id())) {
			if (s.inHub()) {
				return new ButtonState(false, LOCK_LEAVE_ACADEMY_FIRST, false);
			}
			if (!s.canScan()) {
				return new ButtonState(false, LOCK_FINISH_ORBIT, false);
			}
			return new ButtonState(true, null, false);
		}

		if (entry.id().equals(ManualCatalog.INTRO_JOIN.id())) {
			boolean wouldLock = !s.enrolled() && !s.puzzleComplete();
			return new ButtonState(true, null, wouldLock);
		}

		boolean needsConfirmation = entry.confirmPolicy() == ManualCatalog.ConfirmPolicy.ALWAYS;
		return new ButtonState(true, null, needsConfirmation);
	}

	public static GuideState evaluateGuide(Snapshot s) {
		Objects.requireNonNull(s, "snapshot");

		HowToPlayStep current;
		String nextKey;
		List<String> nextArgs;
		boolean allDone = false;

		if (s.enrolled() && !s.puzzleComplete()) {
			current = HowToPlayStep.ORBIT_BUILDER;
			nextKey = NEXT_ORBIT_BUILDER;
			nextArgs = List.of(
				String.valueOf(s.currentOrbitStage()),
				String.valueOf(s.orbitPlacedCount()),
				String.valueOf(OrbitPuzzle.SLOTS)
			);
		} else if (s.enrolled() && (s.inHub() || !s.hasScanner())) {
			current = HowToPlayStep.COLLECT_AND_LEAVE;
			if (s.inHub() && !s.hasScanner()) {
				nextKey = NEXT_COLLECT_AND_LEAVE;
			} else if (s.inHub()) {
				nextKey = NEXT_LEAVE_ACADEMY;
			} else {
				nextKey = NEXT_COLLECT_SCANNER;
			}
			nextArgs = List.of();
		} else if (s.onPlanet()) {
			if (!s.isCurrentPlanetQuizzed()) {
				current = HowToPlayStep.WIKI_AND_QUIZ;
				nextKey = NEXT_WIKI_AND_QUIZ;
				nextArgs = List.of(capitalize(s.currentPlanet().id()));
			} else {
				current = HowToPlayStep.RETURN_AND_REPEAT;
				if (s.allBodiesExplored()) {
					nextKey = NEXT_RETURN_COMPLETE;
					nextArgs = List.of();
				} else {
					nextKey = NEXT_RETURN_AND_REPEAT;
					nextArgs = List.of(String.valueOf(s.starChartCount()), String.valueOf(StarChart.TOTAL));
				}
			}
		} else if (s.allBodiesExplored()) {
			current = HowToPlayStep.RETURN_AND_REPEAT;
			nextKey = NEXT_ALL_EXPLORED;
			nextArgs = List.of(String.valueOf(s.quizzedCount()), String.valueOf(StarChart.TOTAL));
			allDone = true;
		} else {
			current = HowToPlayStep.DRAW_ON_PAPER;
			if (s.starChartCount() == 0) {
				nextKey = NEXT_DRAW_AND_SCAN;
				nextArgs = List.of();
			} else {
				nextKey = NEXT_EXPLORE_MORE;
				nextArgs = List.of(String.valueOf(s.starChartCount()), String.valueOf(StarChart.TOTAL));
			}
		}

		List<StepState> steps = new ArrayList<>(HowToPlayStep.values().length);
		for (HowToPlayStep step : HowToPlayStep.values()) {
			StepStatus status;
			if (!s.enrolled() && (step == HowToPlayStep.ORBIT_BUILDER || step == HowToPlayStep.COLLECT_AND_LEAVE)) {
				status = StepStatus.SKIPPED;
			} else if (allDone) {
				status = StepStatus.DONE;
			} else if (step.ordinal() < current.ordinal()) {
				status = StepStatus.DONE;
			} else if (step == current) {
				status = StepStatus.CURRENT;
			} else {
				status = StepStatus.UPCOMING;
			}
			steps.add(new StepState(step, status));
		}

		return new GuideState(steps, current, nextKey, nextArgs);
	}

	private static String capitalize(String id) {
		if (id == null || id.isEmpty()) return "";
		return Character.toUpperCase(id.charAt(0)) + id.substring(1);
	}
}
