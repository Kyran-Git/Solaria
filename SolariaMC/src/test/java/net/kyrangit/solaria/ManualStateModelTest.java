package net.kyrangit.solaria;

import net.kyrangit.solaria.blueprint.AstronomyClass;
import net.kyrangit.solaria.intro.OrbitPuzzle;
import net.kyrangit.solaria.intro.StarChart;
import net.kyrangit.solaria.manual.ManualCatalog;
import net.kyrangit.solaria.manual.ManualCatalog.Entry;
import net.kyrangit.solaria.manual.ManualCatalog.Tab;
import net.kyrangit.solaria.manual.ManualStateModel;
import net.kyrangit.solaria.manual.ManualStateModel.ButtonState;
import net.kyrangit.solaria.manual.ManualStateModel.GuideState;
import net.kyrangit.solaria.manual.ManualStateModel.HowToPlayStep;
import net.kyrangit.solaria.manual.ManualStateModel.Snapshot;
import net.kyrangit.solaria.manual.ManualStateModel.StepState;
import net.kyrangit.solaria.manual.ManualStateModel.StepStatus;
import net.kyrangit.solaria.quiz.QuizServer;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Exhaustive headless verification of {@link ManualStateModel} across all four user personas
 * (not enrolled, enrolled unfinished, enrolled finished, teacher) plus edge cases,
 * confirmation policies, {@link HowToPlayStep} progression, and Star Chart 10/10 completion.
 */
public final class ManualStateModelTest {
	private static final Set<String> ALWAYS_CONFIRM_IDS = Set.of(
		ManualCatalog.INTRO_DISABLE.id(),
		ManualCatalog.INTRO_REBUILD.id(),
		ManualCatalog.INTRO_ENROLL.id(),
		ManualCatalog.INTRO_UNLOCK.id()
	);

	private static final Set<String> NEVER_CONFIRM_IDS = Set.of(
		ManualCatalog.STATUS.id(),
		ManualCatalog.SERVICE_HEALTH.id(),
		ManualCatalog.CONFIG_RELOAD.id(),
		ManualCatalog.VISIT.id(),
		ManualCatalog.INTRO_ENABLE.id(),
		ManualCatalog.QUIZ.id(),
		ManualCatalog.RETURN.id(),
		ManualCatalog.INTRO_LEAVE.id(),
		ManualCatalog.INTRO_SCANNER.id(),
		ManualCatalog.INTRO_CHART.id(),
		ManualCatalog.INTRO_STATUS.id(),
		ManualCatalog.SCANNER_MENU.id(),
		ManualCatalog.TRAINING_SHOW.id(),
		ManualCatalog.TRAINING_HIDE.id()
	);

	private static int assertions;

	public static void main(String[] args) {
		verifyConfirmationPartitionCoversAllEntries();
		verifyNotEnrolledPersona();
		verifyEnrolledUnfinishedPersona();
		verifyEnrolledFinishedPersona();
		verifyTeacherPersona();
		verifyStarChartAndQuizMaskProgression();
		verifySnapshotNormalizationEdgeCases();
		System.out.println("Manual state model check (synthetic): " + assertions + " assertions passed.");
	}

	private static void verifyConfirmationPartitionCoversAllEntries() {
		check(ALWAYS_CONFIRM_IDS.size() + NEVER_CONFIRM_IDS.size() + 1 == ManualCatalog.entries().size(),
			"confirmation test sets cover every ManualCatalog entry (including intro_join)");
		for (Entry entry : ManualCatalog.entries()) {
			boolean inAlways = ALWAYS_CONFIRM_IDS.contains(entry.id());
			boolean inNever = NEVER_CONFIRM_IDS.contains(entry.id());
			boolean isJoin = entry.id().equals(ManualCatalog.INTRO_JOIN.id());
			check((inAlways ? 1 : 0) + (inNever ? 1 : 0) + (isJoin ? 1 : 0) == 1,
				entry.id() + " belongs to exactly one confirmation category");
		}
	}

	private static void verifyNotEnrolledPersona() {
		// 1a. Not enrolled in overworld, no scanner, orbit=0, no return anchor.
		Snapshot overworld = new Snapshot(false, 0, false, false, null, 0, 0, false, false, false, false);
		check(overworld.canScan(), "not enrolled canScan");
		check(!overworld.puzzleComplete(), "not enrolled orbit=0 not puzzleComplete");
		check(!overworld.onPlanet(), "overworld not onPlanet");
		check(!overworld.allBodiesExplored(), "overworld not allBodiesExplored");
		assertConfirmPolicies(overworld, "not-enrolled overworld");

		assertButton(ManualCatalog.INTRO_JOIN, overworld, true, null, true, "not-enrolled join confirms lock");
		assertButton(ManualCatalog.INTRO_SCANNER, overworld, false, ManualStateModel.LOCK_FINISH_ORBIT, false,
			"not-enrolled scanner locked until orbit complete");
		assertButton(ManualCatalog.INTRO_LEAVE, overworld, false, ManualStateModel.LOCK_NOT_IN_ACADEMY, false,
			"not-enrolled leave locked outside hub");
		assertButton(ManualCatalog.RETURN, overworld, false, ManualStateModel.LOCK_NO_RETURN_TARGET, false,
			"not-enrolled return locked without anchor");
		assertButton(ManualCatalog.QUIZ, overworld, true, null, false, "not-enrolled quiz enabled");
		assertButton(ManualCatalog.SCANNER_MENU, overworld, true, null, false, "not-enrolled solariascan enabled");
		assertButton(ManualCatalog.INTRO_STATUS, overworld, true, null, false, "not-enrolled intro status enabled");
		assertButton(ManualCatalog.INTRO_CHART, overworld, true, null, false, "not-enrolled intro chart enabled");
		assertButton(ManualCatalog.TRAINING_SHOW, overworld, true, null, false, "not-enrolled training show enabled");
		assertButton(ManualCatalog.TRAINING_HIDE, overworld, true, null, false, "not-enrolled training hide enabled");
		assertAllTeacherButtonsLocked(overworld, "not-enrolled overworld");

		GuideState owGuide = ManualStateModel.evaluateGuide(overworld);
		check(owGuide.currentStep() == HowToPlayStep.DRAW_ON_PAPER, "not-enrolled overworld highlights DRAW_ON_PAPER");
		check(owGuide.nextStepLangKey().equals(ManualStateModel.NEXT_DRAW_AND_SCAN), "not-enrolled next key DRAW_AND_SCAN");
		check(owGuide.nextStepArgs().isEmpty(), "DRAW_AND_SCAN has no args");
		check(statusOf(owGuide, HowToPlayStep.ORBIT_BUILDER) == StepStatus.SKIPPED, "ORBIT_BUILDER skipped when not enrolled");
		check(statusOf(owGuide, HowToPlayStep.COLLECT_AND_LEAVE) == StepStatus.SKIPPED, "COLLECT_AND_LEAVE skipped when not enrolled");
		check(owGuide.visibleSteps().size() == HowToPlayStep.values().length - 2, "visibleSteps omits 2 Academy steps");
		check(owGuide.visibleSteps().stream().noneMatch(s -> s.status() == StepStatus.SKIPPED),
			"visibleSteps contains zero SKIPPED entries");

		// 1b. Not enrolled on a planet with return anchor (unquizzed).
		int marsMask = StarChart.visit(0, AstronomyClass.MARS);
		Snapshot onMars = new Snapshot(false, 0, false, false, "mars", marsMask, 0, true, false, false, false);
		assertConfirmPolicies(onMars, "not-enrolled on mars");
		assertButton(ManualCatalog.INTRO_JOIN, onMars, true, null, true, "not-enrolled on mars join confirms lock");
		assertButton(ManualCatalog.RETURN, onMars, true, null, false, "not-enrolled on mars return enabled");
		assertButton(ManualCatalog.QUIZ, onMars, true, null, false, "not-enrolled on mars quiz enabled");
		assertButton(ManualCatalog.INTRO_SCANNER, onMars, false, ManualStateModel.LOCK_FINISH_ORBIT, false,
			"not-enrolled on mars scanner locked");
		assertButton(ManualCatalog.INTRO_LEAVE, onMars, false, ManualStateModel.LOCK_NOT_IN_ACADEMY, false,
			"not-enrolled on mars leave locked");
		assertAllTeacherButtonsLocked(onMars, "not-enrolled on mars");

		GuideState marsGuide = ManualStateModel.evaluateGuide(onMars);
		check(marsGuide.currentStep() == HowToPlayStep.WIKI_AND_QUIZ, "unquizzed planet highlights WIKI_AND_QUIZ");
		check(marsGuide.nextStepLangKey().equals(ManualStateModel.NEXT_WIKI_AND_QUIZ), "unquizzed planet next key");
		check(marsGuide.nextStepArgs().equals(List.of("Mars")), "unquizzed planet arg is capitalized Mars");
		check(marsGuide.visibleSteps().size() == HowToPlayStep.values().length - 2, "Academy steps skipped on planet too");

		// 1c. Not enrolled on a planet already quizzed (partial chart).
		Snapshot onMarsQuizzed = new Snapshot(false, 0, false, false, "mars", marsMask, marsMask, true, false, false, false);
		GuideState marsQuizzedGuide = ManualStateModel.evaluateGuide(onMarsQuizzed);
		check(marsQuizzedGuide.currentStep() == HowToPlayStep.RETURN_AND_REPEAT, "quizzed planet highlights RETURN_AND_REPEAT");
		check(marsQuizzedGuide.nextStepLangKey().equals(ManualStateModel.NEXT_RETURN_AND_REPEAT), "partial quizzed planet key");
		check(marsQuizzedGuide.nextStepArgs().equals(List.of("1", "10")), "partial quizzed planet args");

		// 1d. Not enrolled inside hub with orbit=0.
		Snapshot inHubUnenrolled = new Snapshot(false, 0, false, true, null, 0, 0, true, false, true, false);
		assertButton(ManualCatalog.INTRO_LEAVE, inHubUnenrolled, false, ManualStateModel.LOCK_FINISH_ORBIT, false,
			"not-enrolled in hub leave locked until orbit complete");
		assertButton(ManualCatalog.RETURN, inHubUnenrolled, false, ManualStateModel.LOCK_FINISH_ORBIT, false,
			"not-enrolled in hub return locked until orbit complete");
		assertButton(ManualCatalog.INTRO_JOIN, inHubUnenrolled, true, null, true,
			"not-enrolled in hub join still confirms lock");
	}

	private static void verifyEnrolledUnfinishedPersona() {
		// Representative masks across stage 1, stage 2, and stage 3 (partial and stage-boundary).
		int[][] cases = {
			{0, 1, 0},                               // stage 1 empty
			{0b0101, 1, 2},                          // stage 1 partial
			{0b1111, 2, 4},                          // stage 2 start
			{0b0111111, 2, 6},                       // stage 2 partial
			{511, 3, 9},                             // stage 3 start
			{511 | (1 << 9) | (1 << 11), 3, 11},     // stage 3 partial
			{OrbitPuzzle.ALL ^ (1 << 12), 3, 12}     // one core left
		};

		for (int[] c : cases) {
			int mask = c[0];
			int expectedStage = c[1];
			int expectedCount = c[2];
			String tag = "enrolled-unfinished mask=" + mask + " (s" + expectedStage + " c" + expectedCount + ")";
			Snapshot s = new Snapshot(true, mask, false, true, null, 0, 0, true, false, true, false);
			check(!s.canScan(), tag + " cannot scan");
			check(!s.puzzleComplete(), tag + " puzzle incomplete");
			check(s.currentOrbitStage() == expectedStage, tag + " currentOrbitStage");
			check(s.orbitPlacedCount() == expectedCount, tag + " orbitPlacedCount");
			assertConfirmPolicies(s, tag);

			assertButton(ManualCatalog.INTRO_LEAVE, s, false, ManualStateModel.LOCK_FINISH_ORBIT, false, tag + " leave");
			assertButton(ManualCatalog.INTRO_SCANNER, s, false, ManualStateModel.LOCK_FINISH_ORBIT, false, tag + " scanner");
			assertButton(ManualCatalog.RETURN, s, false, ManualStateModel.LOCK_FINISH_ORBIT, false, tag + " return");
			assertButton(ManualCatalog.INTRO_JOIN, s, true, null, false, tag + " join no lock confirm");
			assertButton(ManualCatalog.QUIZ, s, true, null, false, tag + " quiz");
			assertButton(ManualCatalog.INTRO_STATUS, s, true, null, false, tag + " intro status");
			assertButton(ManualCatalog.INTRO_CHART, s, true, null, false, tag + " intro chart");
			assertButton(ManualCatalog.SCANNER_MENU, s, true, null, false, tag + " solariascan");
			assertButton(ManualCatalog.TRAINING_SHOW, s, true, null, false, tag + " training show");
			assertButton(ManualCatalog.TRAINING_HIDE, s, true, null, false, tag + " training hide");
			assertAllTeacherButtonsLocked(s, tag);

			GuideState g = ManualStateModel.evaluateGuide(s);
			check(g.currentStep() == HowToPlayStep.ORBIT_BUILDER, tag + " highlights ORBIT_BUILDER");
			check(g.nextStepLangKey().equals(ManualStateModel.NEXT_ORBIT_BUILDER), tag + " next key ORBIT_BUILDER");
			check(g.nextStepArgs().equals(List.of(String.valueOf(expectedStage), String.valueOf(expectedCount), "13")),
				tag + " next args match stage/count/13");
			check(g.visibleSteps().size() == HowToPlayStep.values().length, tag + " all 9 steps visible when enrolled");
			check(statusOf(g, HowToPlayStep.JOIN_WORLD) == StepStatus.DONE, tag + " JOIN_WORLD done");
			check(statusOf(g, HowToPlayStep.ORBIT_BUILDER) == StepStatus.CURRENT, tag + " ORBIT_BUILDER current");
			check(statusOf(g, HowToPlayStep.COLLECT_AND_LEAVE) == StepStatus.UPCOMING, tag + " COLLECT_AND_LEAVE upcoming");
		}
	}

	private static void verifyEnrolledFinishedPersona() {
		// 3a. Inside Academy without scanner.
		Snapshot inHubNoScanner = new Snapshot(true, OrbitPuzzle.ALL, false, true, null, 0, 0, true, false, true, false);
		check(inHubNoScanner.puzzleComplete() && inHubNoScanner.canScan(), "finished in hub canScan");
		check(inHubNoScanner.currentOrbitStage() == 0, "finished currentOrbitStage is 0");
		check(inHubNoScanner.orbitPlacedCount() == OrbitPuzzle.SLOTS, "finished orbitPlacedCount is 13");
		assertConfirmPolicies(inHubNoScanner, "finished in hub no scanner");
		assertButton(ManualCatalog.INTRO_LEAVE, inHubNoScanner, true, null, false, "finished in hub leave enabled");
		assertButton(ManualCatalog.INTRO_SCANNER, inHubNoScanner, true, null, false, "finished in hub scanner enabled");
		assertButton(ManualCatalog.RETURN, inHubNoScanner, true, null, false, "finished in hub return enabled");
		assertButton(ManualCatalog.INTRO_JOIN, inHubNoScanner, true, null, false, "finished in hub join no confirm");
		assertButton(ManualCatalog.VISIT, inHubNoScanner, false, ManualStateModel.LOCK_TEACHER_ONLY, false,
			"student visit locked teacher_only in hub");
		GuideState gNoScanner = ManualStateModel.evaluateGuide(inHubNoScanner);
		check(gNoScanner.currentStep() == HowToPlayStep.COLLECT_AND_LEAVE, "finished in hub highlights COLLECT_AND_LEAVE");
		check(gNoScanner.nextStepLangKey().equals(ManualStateModel.NEXT_COLLECT_AND_LEAVE), "no scanner next key");

		// 3b. Inside Academy WITH scanner.
		Snapshot inHubWithScanner = new Snapshot(true, OrbitPuzzle.ALL, true, true, null, 0, 0, true, false, true, false);
		GuideState gWithScanner = ManualStateModel.evaluateGuide(inHubWithScanner);
		check(gWithScanner.currentStep() == HowToPlayStep.COLLECT_AND_LEAVE, "with scanner in hub still COLLECT_AND_LEAVE");
		check(gWithScanner.nextStepLangKey().equals(ManualStateModel.NEXT_LEAVE_ACADEMY), "with scanner next key leave");

		// 3c. Outside Academy WITHOUT scanner.
		Snapshot outsideNoScanner = new Snapshot(true, OrbitPuzzle.ALL, false, false, null, 0, 0, false, false, true, false);
		GuideState gOutsideNoScanner = ManualStateModel.evaluateGuide(outsideNoScanner);
		check(gOutsideNoScanner.currentStep() == HowToPlayStep.COLLECT_AND_LEAVE, "outside without scanner COLLECT_AND_LEAVE");
		check(gOutsideNoScanner.nextStepLangKey().equals(ManualStateModel.NEXT_COLLECT_SCANNER), "outside collect scanner key");

		// 3d. Outside Academy WITH scanner in overworld, no return anchor.
		Snapshot owNoAnchor = new Snapshot(true, OrbitPuzzle.ALL, true, false, null, 0, 0, false, false, true, false);
		assertConfirmPolicies(owNoAnchor, "finished overworld no anchor");
		assertButton(ManualCatalog.INTRO_LEAVE, owNoAnchor, false, ManualStateModel.LOCK_NOT_IN_ACADEMY, false,
			"finished overworld leave locked not_in_academy");
		assertButton(ManualCatalog.INTRO_SCANNER, owNoAnchor, true, null, false, "finished overworld scanner enabled");
		assertButton(ManualCatalog.RETURN, owNoAnchor, false, ManualStateModel.LOCK_NO_RETURN_TARGET, false,
			"finished overworld return locked without anchor");
		assertButton(ManualCatalog.INTRO_JOIN, owNoAnchor, true, null, false,
			"finished overworld join does not confirm lock");
		GuideState gOw0 = ManualStateModel.evaluateGuide(owNoAnchor);
		check(gOw0.currentStep() == HowToPlayStep.DRAW_ON_PAPER, "finished overworld highlights DRAW_ON_PAPER");
		check(gOw0.nextStepLangKey().equals(ManualStateModel.NEXT_DRAW_AND_SCAN), "finished overworld starChart=0 key");
		check(statusOf(gOw0, HowToPlayStep.ORBIT_BUILDER) == StepStatus.DONE, "ORBIT_BUILDER DONE after completion");
		check(statusOf(gOw0, HowToPlayStep.COLLECT_AND_LEAVE) == StepStatus.DONE, "COLLECT_AND_LEAVE DONE after leaving");

		// 3e. Outside Academy WITH scanner, has return anchor, partial star chart.
		int fiveBodies = 0;
		AstronomyClass[] vals = AstronomyClass.values();
		for (int i = 0; i < 5; i++) fiveBodies = StarChart.visit(fiveBodies, vals[i]);
		Snapshot owWithAnchor = new Snapshot(true, OrbitPuzzle.ALL, true, false, null, fiveBodies, 0, true, false, true, false);
		assertButton(ManualCatalog.RETURN, owWithAnchor, true, null, false, "finished overworld return enabled with anchor");
		GuideState gOw5 = ManualStateModel.evaluateGuide(owWithAnchor);
		check(gOw5.currentStep() == HowToPlayStep.DRAW_ON_PAPER, "partial chart in overworld highlights DRAW_ON_PAPER");
		check(gOw5.nextStepLangKey().equals(ManualStateModel.NEXT_EXPLORE_MORE), "partial chart key EXPLORE_MORE");
		check(gOw5.nextStepArgs().equals(List.of("5", "10")), "partial chart args 5/10");

		// 3f. Visiting a planet: unquizzed vs quizzed (partial and full chart).
		int saturnMask = StarChart.visit(0, AstronomyClass.SATURN);
		Snapshot onSaturnUnquizzed = new Snapshot(true, OrbitPuzzle.ALL, true, false, "saturn",
			fiveBodies | saturnMask, 0, true, false, true, false);
		assertButton(ManualCatalog.RETURN, onSaturnUnquizzed, true, null, false, "planet unquizzed return enabled");
		GuideState gSaturn = ManualStateModel.evaluateGuide(onSaturnUnquizzed);
		check(gSaturn.currentStep() == HowToPlayStep.WIKI_AND_QUIZ, "on unquizzed saturn highlights WIKI_AND_QUIZ");
		check(gSaturn.nextStepLangKey().equals(ManualStateModel.NEXT_WIKI_AND_QUIZ), "on unquizzed saturn key");
		check(gSaturn.nextStepArgs().equals(List.of("Saturn")), "on unquizzed saturn arg");

		Snapshot onSaturnQuizzed = new Snapshot(true, OrbitPuzzle.ALL, true, false, "saturn",
			fiveBodies | saturnMask, saturnMask, true, false, true, false);
		GuideState gSaturnQ = ManualStateModel.evaluateGuide(onSaturnQuizzed);
		check(gSaturnQ.currentStep() == HowToPlayStep.RETURN_AND_REPEAT, "on quizzed saturn highlights RETURN_AND_REPEAT");
		check(gSaturnQ.nextStepLangKey().equals(ManualStateModel.NEXT_RETURN_AND_REPEAT), "on quizzed saturn key");
		check(gSaturnQ.nextStepArgs().equals(List.of("6", "10")), "on quizzed saturn args 6/10");

		Snapshot onSaturnAllExplored = new Snapshot(true, OrbitPuzzle.ALL, true, false, "saturn",
			StarChart.ALL, saturnMask, true, false, true, false);
		GuideState gSaturnAll = ManualStateModel.evaluateGuide(onSaturnAllExplored);
		check(gSaturnAll.currentStep() == HowToPlayStep.RETURN_AND_REPEAT, "all explored on planet RETURN_AND_REPEAT");
		check(gSaturnAll.nextStepLangKey().equals(ManualStateModel.NEXT_RETURN_COMPLETE), "all explored on planet key");
		check(gSaturnAll.nextStepArgs().isEmpty(), "RETURN_COMPLETE has no args");
	}

	private static void verifyTeacherPersona() {
		Snapshot[] teacherStates = {
			new Snapshot(false, 0, false, false, null, 0, 0, false, true, false, false),                // not enrolled overworld
			new Snapshot(true, 0b0011, false, true, null, 0, 0, true, true, true, false),               // enrolled unfinished in hub
			new Snapshot(true, 0b0011, false, false, null, 0, 0, false, true, true, false),             // enrolled unfinished outside hub
			new Snapshot(true, OrbitPuzzle.ALL, false, true, null, 0, 0, true, true, true, false),      // enrolled finished in hub
			new Snapshot(true, OrbitPuzzle.ALL, true, false, null, 0, 0, false, true, true, false),     // enrolled finished overworld
			new Snapshot(true, OrbitPuzzle.ALL, true, false, "earth", StarChart.visit(0, AstronomyClass.EARTH),
				0, true, true, true, true)                                                              // enrolled finished on planet + lowEffects
		};

		for (Snapshot s : teacherStates) {
			String tag = "teacher(enrolled=" + s.enrolled() + ",complete=" + s.puzzleComplete()
				+ ",inHub=" + s.inHub() + ",planet=" + s.currentPlanetId() + ")";
			assertConfirmPolicies(s, tag);

			for (Entry entry : ManualCatalog.entriesFor(Tab.TEACHER)) {
				ButtonState bs = ManualStateModel.evaluateButton(entry, s);
				if (entry.id().equals(ManualCatalog.VISIT.id())) {
					if (s.inHub()) {
						check(!bs.enabled(), tag + " visit disabled inside hub");
						check(ManualStateModel.LOCK_LEAVE_ACADEMY_FIRST.equals(bs.lockTooltipKey()),
							tag + " visit lock tooltip is leave_academy_first");
					} else if (!s.canScan()) {
						check(!bs.enabled(), tag + " visit disabled when !canScan outside hub");
						check(ManualStateModel.LOCK_FINISH_ORBIT.equals(bs.lockTooltipKey()),
							tag + " visit lock tooltip is finish_orbit");
					} else {
						check(bs.enabled() && bs.lockTooltipKey() == null, tag + " visit enabled outside hub when canScan");
					}
					check(!bs.needsConfirmation(), tag + " visit never confirms");
				} else {
					boolean expectedConfirm = ALWAYS_CONFIRM_IDS.contains(entry.id());
					check(bs.enabled(), tag + " teacher button enabled: " + entry.id());
					check(bs.lockTooltipKey() == null, tag + " teacher button has no lock tooltip: " + entry.id());
					check(bs.needsConfirmation() == expectedConfirm,
						tag + " teacher confirm flag for " + entry.id() + " expected " + expectedConfirm);
				}
			}

			// Student counterpart must lock every teacher tab button with teacher_only.
			Snapshot student = new Snapshot(s.enrolled(), s.orbitMask(), s.hasScanner(), s.inHub(),
				s.currentPlanetId(), s.starChartMask(), s.quizzedMask(), s.hasReturnAnchor(),
				false, s.introEnabled(), s.lowEffects());
			assertAllTeacherButtonsLocked(student, "student-counterpart-" + tag);
		}
	}

	private static void verifyStarChartAndQuizMaskProgression() {
		int chart = 0;
		Map<String, Integer> bestScores = new HashMap<>();
		for (AstronomyClass body : AstronomyClass.values()) {
			chart = StarChart.visit(chart, body);
			bestScores.put(body.id(), 3);
			int quizzed = QuizServer.quizzedMask(bestScores);
			Snapshot s = new Snapshot(true, OrbitPuzzle.ALL, true, false, null, chart, quizzed, false, false, true, false);
			GuideState g = ManualStateModel.evaluateGuide(s);
			if (chart == StarChart.ALL) {
				check(s.allBodiesExplored(), "10/10 star chart marks allBodiesExplored");
				check(s.starChartCount() == 10 && s.quizzedCount() == 10, "10/10 counts match");
				check(g.currentStep() == HowToPlayStep.RETURN_AND_REPEAT, "10/10 currentStep RETURN_AND_REPEAT");
				check(g.nextStepLangKey().equals(ManualStateModel.NEXT_ALL_EXPLORED), "10/10 next key NEXT_ALL_EXPLORED");
				check(g.nextStepArgs().equals(List.of("10", "10")), "10/10 args are 10/10");
				for (StepState step : g.steps()) {
					check(step.status() == StepStatus.DONE, "10/10 enrolled marks step DONE: " + step.step());
				}
			} else {
				check(!s.allBodiesExplored(), body.id() + " partial chart not allBodiesExplored");
				check(g.currentStep() == HowToPlayStep.DRAW_ON_PAPER, body.id() + " partial chart DRAW_ON_PAPER");
				check(g.nextStepLangKey().equals(ManualStateModel.NEXT_EXPLORE_MORE), body.id() + " partial EXPLORE_MORE");
				check(g.nextStepArgs().equals(List.of(String.valueOf(s.starChartCount()), "10")),
					body.id() + " partial args match count/10");
			}
		}

		// Not-enrolled 10/10 with partial quizzes (7/10): Academy steps stay SKIPPED, rest DONE.
		int sevenQuizzed = 0;
		for (int i = 0; i < 7; i++) sevenQuizzed = StarChart.visit(sevenQuizzed, AstronomyClass.values()[i]);
		Snapshot unenrolledComplete = new Snapshot(false, 0, false, false, null, StarChart.ALL, sevenQuizzed,
			false, false, false, false);
		GuideState ucGuide = ManualStateModel.evaluateGuide(unenrolledComplete);
		check(ucGuide.nextStepLangKey().equals(ManualStateModel.NEXT_ALL_EXPLORED), "unenrolled 10/10 NEXT_ALL_EXPLORED");
		check(ucGuide.nextStepArgs().equals(List.of("7", "10")), "unenrolled 10/10 reports 7/10 quizzed");
		for (StepState step : ucGuide.steps()) {
			StepStatus expected = (step.step() == HowToPlayStep.ORBIT_BUILDER || step.step() == HowToPlayStep.COLLECT_AND_LEAVE)
				? StepStatus.SKIPPED : StepStatus.DONE;
			check(step.status() == expected, "unenrolled 10/10 step status for " + step.step());
		}
	}

	private static void verifySnapshotNormalizationEdgeCases() {
		Snapshot blank = new Snapshot(false, 0, false, false, "   ", 0, 0, false, false, false, false);
		check(blank.currentPlanetId() == null && !blank.onPlanet(), "blank planetId normalizes to null");

		Snapshot unknown = new Snapshot(false, 0, false, false, "pluto", 0, 0, false, false, false, false);
		check(unknown.currentPlanet() == null && !unknown.onPlanet() && !unknown.isCurrentPlanetQuizzed(),
			"unknown planetId (pluto) is not a valid planet");

		Snapshot padded = new Snapshot(false, 0, false, false, "  earth  ", 0,
			StarChart.visit(0, AstronomyClass.EARTH), false, false, false, false);
		check("earth".equals(padded.currentPlanetId()), "padded planetId trims whitespace");
		check(padded.currentPlanet() == AstronomyClass.EARTH && padded.onPlanet(), "trimmed planetId resolves");
		check(padded.isCurrentPlanetQuizzed(), "quizzedMask matches resolved planet");
	}

	private static void assertAllTeacherButtonsLocked(Snapshot s, String tag) {
		for (Entry entry : ManualCatalog.entriesFor(Tab.TEACHER)) {
			assertButton(entry, s, false, ManualStateModel.LOCK_TEACHER_ONLY, false,
				tag + " teacher-only lock " + entry.id());
		}
	}

	private static void assertConfirmPolicies(Snapshot s, String tag) {
		for (Entry entry : ManualCatalog.entries()) {
			ButtonState bs = ManualStateModel.evaluateButton(entry, s);
			if (entry.tab() == Tab.TEACHER && !s.teacher()) {
				check(!bs.needsConfirmation(), tag + " locked teacher entry never confirms: " + entry.id());
			} else if (ALWAYS_CONFIRM_IDS.contains(entry.id())) {
				check(bs.needsConfirmation(), tag + " always-confirm entry confirms: " + entry.id());
			} else if (NEVER_CONFIRM_IDS.contains(entry.id())) {
				check(!bs.needsConfirmation(), tag + " never-confirm entry does not confirm: " + entry.id());
			} else if (entry.id().equals(ManualCatalog.INTRO_JOIN.id())) {
				boolean expected = !s.enrolled() && !s.puzzleComplete();
				check(bs.needsConfirmation() == expected,
					tag + " intro_join confirm=" + expected + " (got " + bs.needsConfirmation() + ")");
			}
		}
	}

	private static void assertButton(
		Entry entry,
		Snapshot s,
		boolean expectedEnabled,
		String expectedLockKey,
		boolean expectedConfirm,
		String label
	) {
		ButtonState bs = ManualStateModel.evaluateButton(entry, s);
		check(bs.enabled() == expectedEnabled, label + " enabled expected=" + expectedEnabled + " got=" + bs.enabled());
		check(expectedLockKey == null ? bs.lockTooltipKey() == null : expectedLockKey.equals(bs.lockTooltipKey()),
			label + " lockKey expected=" + expectedLockKey + " got=" + bs.lockTooltipKey());
		check(bs.needsConfirmation() == expectedConfirm,
			label + " confirm expected=" + expectedConfirm + " got=" + bs.needsConfirmation());
	}

	private static StepStatus statusOf(GuideState guide, HowToPlayStep target) {
		for (StepState step : guide.steps()) {
			if (step.step() == target) return step.status();
		}
		throw new AssertionError("Missing step in GuideState: " + target);
	}

	private static void check(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError("Manual state model check failed: " + message);
		}
		assertions++;
	}
}
