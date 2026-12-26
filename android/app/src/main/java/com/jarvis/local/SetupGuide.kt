package com.jarvis.local

import com.jarvis.local.companion.FeatureRegistry
import org.json.JSONArray
import org.json.JSONObject

/**
 * The Android setup ("Iris Setup", docs/onboarding/ANDROID_FLOW.md): the state machine and every decision about it,
 * with no Android imports so JVM tests cover it (SetupGuideTest, SetupStateTest). The screens are in SetupActivity;
 * all user-facing text is in res/values/setup_strings.xml (and values-ta).
 *
 * Eleven stages, shown to the user as "Step n of 11"; the permission stage is several one-at-a-time screens
 * ([Step.MICROPHONE] .. [Step.BACKGROUND]) and the companion and notification stages come after it:
 *   1 Welcome, 2 Language, 3 Goals, 4 Connect, 5 Connection, 6 Permissions, 7 Companion, 8 Notifications,
 *   9 First action, 10 Tour, 11 Ready.
 *
 * Nothing here is final for the phone's own state: the saved copy is `onboarding_v1` in the `jarvis` preferences.
 */
internal object SetupGuide {
    const val VERSION = 1
    const val STATE_KEY = "onboarding_v1"

    /** The old guide's marker: set on a fresh start before the guide finished. Kept (never removed) and only read
     *  as evidence that this phone was used before the versioned state existed. */
    const val SHOWN_KEY = "setup_guide_shown"

    enum class Stage { WELCOME, LANGUAGE, GOALS, CONNECT, CONNECTION, PERMISSIONS, COMPANION, NOTIFICATIONS, FIRST_ACTION, TOUR, READY }

    const val STAGE_COUNT = 11

    /** The project's download page: opened in the browser, never fetched here. */
    const val DOWNLOAD_URL = "https://openiris.in/download/"

    /** Android 13 and later refuse some accesses to an app that was not installed from a store, until the owner allows
     *  "restricted settings" in App info. The screen for such an access says how. */
    fun mayBeRestricted(step: Step, sdk: Int): Boolean = when (step) {
        Step.PHONE_CONTROL, Step.PC_NOTIFICATIONS -> sdk >= 33
        Step.COMPANION -> sdk >= 35
        else -> false
    }

    /** Screens, in order. The four permission screens are the one "Permissions" stage. */
    enum class Step(val stage: Stage, val optional: Boolean) {
        WELCOME(Stage.WELCOME, false),
        LANGUAGE(Stage.LANGUAGE, true),
        GOALS(Stage.GOALS, true),
        CONNECT(Stage.CONNECT, true),
        CONNECTION(Stage.CONNECTION, false),
        MICROPHONE(Stage.PERMISSIONS, true),
        PHONE_CONTROL(Stage.PERMISSIONS, true),
        PC_NOTIFICATIONS(Stage.PERMISSIONS, true),
        BACKGROUND(Stage.PERMISSIONS, true),
        COMPANION(Stage.COMPANION, true),
        NOTIFICATIONS(Stage.NOTIFICATIONS, true),
        FIRST_ACTION(Stage.FIRST_ACTION, true),
        TOUR(Stage.TOUR, true),
        READY(Stage.READY, false),
        ;

        /** The steps that ask Android for something (the status screen lists these). */
        val asksPermission get() = this in PERMISSION_STEPS
    }

    val PERMISSION_STEPS = setOf(
        Step.MICROPHONE, Step.PHONE_CONTROL, Step.PC_NOTIFICATIONS, Step.BACKGROUND, Step.COMPANION, Step.NOTIFICATIONS,
    )

    /** "What do you want to do?" The registry decides whether a goal needs the computer, so the tag on the screen
     *  never drifts from the features themselves. Goals without a registry entry say so in [extraNeedsPc]. */
    enum class Goal(val featureIds: List<String>, private val extraNeedsPc: Boolean = false) {
        ASK(listOf("ask_jarvis", "chat_history")),
        TALK(listOf("voice_assistant")),
        PC_REMOTE(listOf("remote_desktop", "pc_files", "pc_status")),
        PHONE_ALERTS(listOf("notification_sync")),
        PHONE_CONTROL(emptyList()),
        COMPANION(emptyList(), extraNeedsPc = true),
        ;

        val needsPc: Boolean
            get() = extraNeedsPc || featureIds.any { FeatureRegistry.get(it)?.capability?.needsPc == true }
    }

    enum class Pc { UNKNOWN, NONE, PAIRED }
    enum class Level { EASY, STANDARD, ADVANCED }
    enum class Source { FRESH, MIGRATED, SKIPPED, FINISHED }

    const val LANG_SYSTEM = "system"
    val LANGUAGES = listOf("en", "ta")

    data class State(
        val version: Int = VERSION,
        val done: Boolean = false,
        val source: Source = Source.FRESH,
        val current: Step = Step.WELCOME,
        val language: String = LANG_SYSTEM,
        val level: Level = Level.STANDARD,
        val goals: Set<Goal> = setOf(Goal.ASK),
        val pc: Pc = Pc.UNKNOWN,
        val completed: Set<Step> = emptySet(),
        val skipped: Set<Step> = emptySet(),
    ) {
        /** Old installs that were carried over (not shown the new setup) still get the old first-run prompts. */
        val legacy get() = source == Source.MIGRATED
    }

    // --- persistence ------------------------------------------------------------------------------------------

    fun toJson(state: State): String = JSONObject()
        .put("v", state.version)
        .put("done", state.done)
        .put("source", state.source.name)
        .put("step", state.current.name)
        .put("lang", state.language)
        .put("level", state.level.name)
        .put("goals", JSONArray(state.goals.map { it.name }))
        .put("pc", state.pc.name)
        .put("completed", JSONArray(state.completed.map { it.name }))
        .put("skipped", JSONArray(state.skipped.map { it.name }))
        .toString()

    /** Null for text that isn't a setup state at all (missing, damaged, not an object, no version). Unknown names
     *  inside it (written by a newer app) are dropped rather than failing; a newer version's `done` is respected. */
    fun fromJson(text: String?): State? {
        if (text.isNullOrBlank()) return null
        return try {
            val json = JSONObject(text)
            if (!json.has("v")) return null
            val version = json.getInt("v")
            if (version < 1) return null
            val default = State()
            State(
                version = version,
                done = json.optBoolean("done", version > VERSION),
                source = enumOrNull<Source>(json.optString("source")) ?: Source.FRESH,
                current = enumOrNull<Step>(json.optString("step")) ?: Step.WELCOME,
                language = json.optString("lang").takeIf { it == LANG_SYSTEM || it in LANGUAGES } ?: LANG_SYSTEM,
                level = enumOrNull<Level>(json.optString("level")) ?: Level.STANDARD,
                goals = enumSet<Goal>(json.optJSONArray("goals"), default.goals),
                pc = enumOrNull<Pc>(json.optString("pc")) ?: Pc.UNKNOWN,
                completed = enumSet<Step>(json.optJSONArray("completed"), emptySet()),
                skipped = enumSet<Step>(json.optJSONArray("skipped"), emptySet()),
            )
        } catch (_: Exception) {
            null
        }
    }

    private inline fun <reified E : Enum<E>> enumOrNull(name: String?): E? =
        enumValues<E>().firstOrNull { it.name == name }

    private inline fun <reified E : Enum<E>> enumSet(array: JSONArray?, default: Set<E>): Set<E> {
        if (array == null) return default
        return (0 until array.length()).mapNotNull { enumOrNull<E>(array.optString(it)) }.toSet()
    }

    // --- launch gate and migration ----------------------------------------------------------------------------

    /** What the old guide and first-run prompts left behind. `Jarvis.hasAddress` is deliberately not evidence: a
     *  local build carries an address from the very first start. */
    data class Legacy(val shownBefore: Boolean, val paired: Boolean, val micGranted: Boolean, val askedOverlay: Boolean) {
        val any get() = shownBefore || paired || micGranted || askedOverlay
    }

    /** [persist] is true when [state] must be written now (first sight of a fresh or migrated phone, or repair of a
     *  damaged copy); [show] is true when setup should open. */
    data class Decision(val state: State, val show: Boolean, val persist: Boolean)

    /**
     * The one launch rule, in this order:
     * 1. A readable saved state wins: complete means never shown, incomplete means resume.
     * 2. No usable saved state and evidence of earlier use (including a damaged copy): complete, "migrated", never shown.
     * 3. Otherwise a fresh install: open at the welcome step.
     */
    fun decide(stored: String?, legacy: Legacy): Decision {
        val saved = fromJson(stored)
        if (saved != null) return Decision(saved, show = !saved.done, persist = false)
        if (legacy.any) {
            val state = State(done = true, source = Source.MIGRATED, current = Step.READY,
                pc = if (legacy.paired) Pc.PAIRED else Pc.UNKNOWN, goals = emptySet())
            return Decision(state, show = false, persist = true)
        }
        return Decision(State(), show = true, persist = true)
    }

    /** With no address the app asks for one: unless the owner already finished setup saying "no computer yet", in
     *  which case the app opens as it is and the Connect row of the setup status offers the way back. */
    fun needsAddressSetup(state: State, hasAddress: Boolean): Boolean =
        !hasAddress && !(state.done && state.pc == Pc.NONE)

    /** The phone's real connection beats what was saved: a lost key means "not paired" whatever the state says. */
    fun effectivePc(state: State, paired: Boolean): Pc = when {
        paired -> Pc.PAIRED
        state.pc == Pc.PAIRED -> Pc.UNKNOWN
        else -> state.pc
    }

    // --- the step list ----------------------------------------------------------------------------------------

    private fun wanted(step: Step, goals: Set<Goal>, sdk: Int, level: Level): Boolean = when (step) {
        Step.MICROPHONE -> Goal.TALK in goals || Goal.COMPANION in goals
        Step.PHONE_CONTROL -> Goal.PHONE_CONTROL in goals
        Step.PC_NOTIFICATIONS -> Goal.PHONE_ALERTS in goals
        // Battery optimisation is jargon: Easy leaves it to the status screen.
        Step.BACKGROUND -> level != Level.EASY && (Goal.TALK in goals || Goal.COMPANION in goals || Goal.PHONE_ALERTS in goals)
        Step.COMPANION -> Goal.COMPANION in goals
        Step.NOTIFICATIONS -> sdk >= 33
        else -> true
    }

    /** Steps that only work with a connected computer: not offered to someone who said "not yet". */
    fun needsPc(step: Step): Boolean = step == Step.PC_NOTIFICATIONS || step == Step.BACKGROUND || step == Step.COMPANION

    fun steps(sdk: Int, goals: Set<Goal>, pc: Pc, level: Level = Level.STANDARD): List<Step> =
        Step.entries.filter { wanted(it, goals, sdk, level) && !(needsPc(it) && pc == Pc.NONE) }

    fun next(current: Step, steps: List<Step>): Step =
        steps.firstOrNull { it.ordinal > current.ordinal } ?: steps.last()

    fun previous(current: Step, steps: List<Step>): Step =
        steps.lastOrNull { it.ordinal < current.ordinal } ?: steps.first()

    /** Where a resumed setup opens: the saved step, or the next one still on the list if goals changed under it. */
    fun resumeAt(state: State, steps: List<Step>): Step =
        if (state.current in steps) state.current else next(state.current, steps)

    /** 1-based number of the stage a step belongs to, out of [STAGE_COUNT]. */
    fun stageNumber(step: Step): Int = step.stage.ordinal + 1

    // --- transitions (each returns the state to save) ---------------------------------------------------------

    /** Leave [step] forward: remembered as done or skipped, and the saved position moves on. Finishing the last
     *  step completes setup. */
    fun advance(state: State, step: Step, skipped: Boolean, steps: List<Step>): State {
        val target = next(step, steps)
        val done = if (step == Step.READY || target == step) true else state.done
        return mark(state, step, skipped).copy(
            current = target,
            done = done,
            source = if (done && !state.done) Source.FINISHED else state.source,
        )
    }

    /** Remember a step as done or skipped without moving the saved position (one step run again from the status). */
    fun mark(state: State, step: Step, skipped: Boolean): State = state.copy(
        completed = if (skipped) state.completed - step else state.completed + step,
        skipped = if (skipped) state.skipped + step else state.skipped - step,
    )

    /** Where "Back" goes from [step]; the first step stays put. */
    fun back(state: State, step: Step, steps: List<Step>): State = state.copy(current = previous(step, steps))

    /** "Skip setup" on the first screen: done, so the app opens normally; the status screen stays available. */
    fun skipAll(state: State): State = state.copy(done = true, source = if (state.done) state.source else Source.SKIPPED)

    /** "Run setup again": from the top, keeping the owner's earlier choices. */
    fun restart(state: State): State = state.copy(done = false, current = Step.WELCOME, completed = emptySet(), skipped = emptySet())

    fun withGoals(state: State, goals: Set<Goal>) = state.copy(goals = goals)
    fun withLanguage(state: State, tag: String) = state.copy(language = if (tag == LANG_SYSTEM || tag in LANGUAGES) tag else LANG_SYSTEM)
    fun withLevel(state: State, level: Level) = state.copy(level = level)
    fun withPc(state: State, pc: Pc) = state.copy(pc = pc)
    fun moveTo(state: State, step: Step) = state.copy(current = step)

    // --- goals and what needs a computer ---------------------------------------------------------------------

    /** Goals the phone cannot deliver without a computer. */
    fun goalsNeedingPc(goals: Set<Goal>): List<Goal> = Goal.entries.filter { it in goals && it.needsPc }

    /** What works with no computer yet: the registry's phone-only features, in registry order. */
    fun phoneOnlyFeatureIds(): List<String> =
        FeatureRegistry.ALL.filter { !it.capability.needsPc && it.stable }.map { it.id }

    /** What waits for a computer: the features among the chosen goals that the registry marks needsPc. */
    fun featureIdsNeedingPc(goals: Set<Goal>): List<String> =
        goals.flatMap { it.featureIds }.distinct().filter { FeatureRegistry.get(it)?.capability?.needsPc == true }

    // --- the tour ---------------------------------------------------------------------------------------------

    enum class TourStop { HOME, ASK, DEVICES, ACTIVITY, SETTINGS }

    /** Easy keeps it to the two that matter most. The tour is cards on this screen, replayable from the status. */
    fun tourStops(level: Level): List<TourStop> =
        if (level == Level.EASY) listOf(TourStop.HOME, TourStop.SETTINGS)
        else listOf(TourStop.HOME, TourStop.ASK, TourStop.DEVICES, TourStop.SETTINGS)

    // --- status and recovery ---------------------------------------------------------------------------------

    enum class Health { DONE, TODO, SKIPPED, NEEDS_PC, OFF }

    data class Item(val step: Step, val health: Health)

    /** What Android says right now. [granted] holds the permission steps whose access is currently given. */
    data class Facts(val paired: Boolean, val granted: Set<Step>)

    /** The setup status: one row per thing setup arranges, from the real permission and connection state, never
     *  from what was ticked. Rows that need action offer to run just that step again. */
    fun status(state: State, facts: Facts, sdk: Int): List<Item> {
        val pc = effectivePc(state, facts.paired)
        val rows = mutableListOf<Item>()
        rows += Item(
            Step.CONNECT,
            when {
                facts.paired -> Health.DONE
                pc == Pc.NONE -> Health.SKIPPED
                else -> Health.TODO
            },
        )
        for (step in Step.entries.filter { it.asksPermission && wanted(it, Goal.entries.toSet(), sdk, Level.ADVANCED) }) {
            val health = when {
                step in facts.granted -> Health.DONE
                needsPc(step) && pc != Pc.PAIRED -> Health.NEEDS_PC
                step in state.skipped -> Health.SKIPPED
                wanted(step, state.goals, sdk, state.level) -> Health.TODO
                else -> Health.OFF
            }
            rows += Item(step, health)
        }
        return rows
    }

    /** Anything the user would want to come back to. */
    fun needsAttention(items: List<Item>): Boolean = items.any { it.health == Health.TODO }
}
