Werewolf Agent — Development Plan

1. Project Background

We are developing a competitive LLM-based agent for a Werewolf game tournament using the starter code provided by the instructor.

Previous development attempts mainly involved modifying prompts, running test games, inspecting individual game logs, and making further adjustments.

We are now restarting the project with a structured, modular, and strategically informed Agent Engineering approach.

Our primary objective is to develop a highly competitive agent capable of winning against other LLM-based agents, while developing a practical understanding of modern agent architectures.

2. Project Objectives

The final agent should aim to demonstrate:

* Reliable memory and information management.
* Consistent reasoning across game rounds.
* Effective hidden-role inference.
* Intelligent role-specific strategies.
* Strategic communication and persuasion.
* Intelligent voting and action selection.
* Long-term strategic planning.
* Robustness against deception and misleading information.
* Adaptability to different opponents.
* Effective use of LLM reasoning capabilities.

The primary objective is competitive performance.

The architectures and strategies described in this document are suggestions rather than restrictions. Feel free to introduce additional techniques, architectures, and strategies that may improve the agent.

3. Understand the Existing Foundation

Inspect the instructor-provided codebase, game documentation, and existing implementation.

Determine:

* Exact game rules, roles, and victory conditions.
* Agent execution lifecycle.
* Available observations and actions.
* Public and private information available to each role.
* Existing LLM integration and prompt construction.
* Existing memory and context management.
* Existing reasoning and decision-making mechanisms.
* Available testing infrastructure.
* Competition constraints and submission requirements.
* Components that are already provided versus components that need to be developed.

Provide a beginner-friendly explanation of the existing architecture, including relevant file paths and functions.

The project owner understands basic LLM and agent concepts but has limited practical experience implementing agents.

The purpose is to understand the foundation upon which we will build a stronger agent.

4. Proposed Agent Architecture

A potential architecture is:

Game Environment
        |
        v
Observation / Event Interface
        |
        v
Game State Management
        |
        v
Structured Memory
        |
        v
Evidence Extraction
        |
        v
Belief Tracking / Role Inference
        |
        v
Strategic Reasoning
        |
        v
Candidate Action Evaluation
        |
        v
Action Selection
        |
        v
Communication / Action Generation
        |
        v
Action Validation
        |
        v
Game Environment

This is a conceptual architecture, not a mandatory implementation.

Consider alternative architectures, including single-agent, multi-agent, hierarchical, and hybrid architectures.

Different components may be implemented using LLM calls, deterministic Python logic, mathematical models, structured outputs, specialized agents, or combinations of these approaches.

Select an architecture that makes effective use of the available models, tools, and competition environment.

5. Potential Improvement Directions

5.1 Game State Management

Maintain a reliable representation of the current game state.

Depending on the available information, this may include:

* Current day and game phase.
* The agent’s own role.
* Living and eliminated players.
* Publicly revealed roles.
* Available legal actions.
* Historical voting results.
* Public announcements.
* Private observations.
* Remaining possible role configurations.
* Conditions under which either faction can win.

Whenever possible, obtain objective game information directly from the environment rather than relying on the LLM to reconstruct it.

5.2 Memory

Explore effective memory architectures that allow the agent to maintain useful information throughout the game.

Potential memory categories include:

Event Memory

* Game announcements.
* Voting events.
* Eliminations.
* Chronological game events.

Player Memory

* Role claims.
* Accusations and defenses.
* Voting history.
* Changes in opinions.
* Contradictions.
* Relationships between players.

Self Memory

* Previous statements.
* Previous votes.
* Public commitments.
* Claimed identity.
* Previously communicated reasoning.
* Information that has already been disclosed.

Strategic Memory

* Current objectives.
* Existing hypotheses.
* Unresolved questions.
* Previous decisions and supporting evidence.
* Long-term plans.
* Potential future alliances or threats.

Consider structured memory, dynamic summarization, selective retrieval, working memory, or other memory mechanisms.

Distinguish verified facts from player claims and speculative interpretations.

5.3 Evidence Extraction

Extract strategically useful information from player messages and game events.

Potential evidence includes:

* Role claims.
* Accusations and defenses.
* Voting intentions.
* Actual votes.
* Contradictions.
* Changes in position.
* Unsupported assertions.
* Potential coordination.
* Relationships between players.
* Differences between public statements and actual actions.

Preserve the source and context of important evidence.

Explore methods for assessing the credibility and strategic relevance of different pieces of evidence.

Recognize that an apparently suspicious action may have multiple explanations.

5.4 Belief Tracking and Hidden-Role Inference

Maintain and update beliefs about other players’ possible identities.

Potential approaches include:

* LLM-based suspicion assessments.
* Rule-based suspicion scores.
* Hybrid reasoning.
* Probabilistic role inference.
* Bayesian belief updating.
* Joint inference over feasible role assignments.
* Multiple competing hypotheses.

A possible player representation is:

Player:
    possible_roles
    suspicion_score
    supporting_evidence
    opposing_evidence
    confidence
    credibility
    influence
    relationships

Use game constraints and available evidence to eliminate impossible or unlikely role assignments.

Consider relationships between players rather than evaluating each player independently.

For example, evidence suggesting that one player is a werewolf may change the probability that another player belongs to the same faction.

However, werewolves may intentionally accuse or vote against their teammates. Therefore, apparent hostility between two players should not automatically be interpreted as evidence that they belong to opposing factions.

Avoid excessive reliance on recent messages or unsupported behavioral assumptions.

5.5 Theory of Mind and Social Reasoning

The agent should reason not only about other players’ actual identities but also about what other players believe.

Potential questions include:

* Who does each player currently suspect?
* Who trusts whom?
* How suspicious do other players consider our agent?
* Which players are likely to influence the next vote?
* Which players are persuadable?
* What information does each player appear to possess?
* How might other players interpret our next action?
* How will a particular action change our perceived identity?

Consider maintaining a representation of other players’ beliefs, credibility, influence, and voting intentions.

This capability may be particularly valuable in games involving other LLM-based agents.

5.6 Role-Specific Strategy

Develop strategies tailored to each role supported by the actual game.

Villager Strategy

* Identify reliable evidence.
* Detect contradictions.
* Infer hidden roles.
* Coordinate votes.
* Evaluate the credibility of other players.
* Resist misleading arguments.
* Avoid unnecessary fragmentation of the good faction’s votes.
* Distinguish genuine evidence from persuasive but unsupported narratives.
* Recognize that werewolves may intentionally sacrifice or accuse their teammates.

Werewolf Strategy

The werewolf’s objective is to maximize the probability of its faction winning, rather than simply protecting every werewolf teammate or maximizing individual survival.

Potential strategies include:

Identity Management

* Maintain a consistent public identity.
* Construct credible explanations.
* Avoid contradictions with previous statements.
* Manage suspicion directed toward oneself.
* Behave consistently with the role being claimed.

Distancing

Avoid creating obvious associations with werewolf teammates.

Depending on the situation:

* Express reasonable doubts about teammates.
* Avoid automatically defending teammates.
* Avoid repeatedly voting together without independent justification.
* Maintain plausible independence in public reasoning.

Bussing and Strategic Teammate Sacrifice

A werewolf should not automatically protect its teammates.

When a teammate is highly likely to be eliminated, defending that teammate may expose the remaining werewolves without meaningfully changing the outcome.

In such situations, consider:

* Supporting the majority vote against the teammate.
* Providing a credible and independently justified accusation.
* Avoiding unnecessary public defense.
* Using the teammate’s elimination to establish credibility.
* Preserving the remaining werewolves’ ability to influence future votes.

The decision should depend on:

* The teammate’s probability of surviving the current vote.
* Whether additional support could realistically change the outcome.
* The exposure risk associated with defending the teammate.
* The credibility gained by voting against the teammate.
* The number of remaining werewolves.
* The current faction balance.
* The expected consequences for future rounds.

Do not apply teammate sacrifice mechanically.

If protecting a teammate can secure an immediate victory or preserve a significant strategic advantage, protection may be preferable.

Evaluate both short-term and long-term faction utility.

Selective Defense

When a teammate is accused, consider several possible responses:

* Direct defense.
* Indirect defense.
* Redirecting attention.
* Questioning the quality of the evidence.
* Remaining neutral.
* Distancing.
* Supporting the accusation.

Choose the response according to the game state, public opinion, and expected strategic consequences.

Credibility Building

Consider actions that improve the werewolf’s perceived credibility, even when they provide a limited short-term benefit to the opposing faction.

Examples include:

* Identifying genuine contradictions.
* Providing accurate observations.
* Making reasonable voting decisions.
* Occasionally challenging teammates.
* Maintaining consistent reasoning.

Credibility should be treated as a strategic resource that can influence future votes.

Vote Manipulation and Coalition Management

* Identify players whose votes are uncertain.
* Predict likely voting outcomes.
* Influence undecided players.
* Encourage favorable voting coalitions.
* Avoid unnecessarily revealing coordination between werewolves.
* Adapt to changing public opinion.
* Recognize when further persuasion is unlikely to change the outcome.

Strategic Night Target Selection

If the game supports night eliminations, consider:

* Information possessed by the target.
* Target’s likely role.
* Target’s influence over other players.
* Target’s credibility.
* Target’s ability to identify werewolves.
* Target’s current suspicions.
* Whether eliminating the target would expose a werewolf.
* Whether keeping the target alive could benefit the werewolf faction.

The most suspicious or influential opponent is not necessarily the best elimination target.

For example, an influential villager who strongly suspects another villager may be strategically useful to keep alive.

Seer Strategy, If Supported

* Select informative investigation targets.
* Balance suspicion against expected information gain.
* Consider the strategic value of confirming a trusted or influential player.
* Maintain accurate records of investigation results.
* Decide when to reveal private information.
* Communicate investigation results effectively.
* Anticipate possible counterclaims from werewolves.

Information Revelation Strategy

Do not automatically reveal the seer’s identity on a predetermined day.

Consider:

* Number of remaining players.
* Number of remaining werewolves.
* Information already collected.
* Whether any werewolves have been identified.
* Risk of being eliminated.
* Whether revealing information could change the current vote.
* Expected value of obtaining additional information.
* Availability of protective roles.
* Risk that private information will be lost if the seer is eliminated.

Evaluate whether to remain hidden, partially disclose information, or fully reveal identity and investigation results.

Doctor or Protective Role Strategy, If Supported

* Predict likely attack targets.
* Evaluate the strategic value of protecting different players.
* Consider the information possessed by potential targets.
* Consider whether the werewolves may anticipate protection.
* Adapt protection decisions to the evolving game state.

Develop additional strategies for other roles based on the actual game mechanics.

5.7 Reasoning Architecture and Multi-Agent Systems

Explore whether separating reasoning responsibilities can improve decision quality.

Potential specialized components or agents include:

Analyst

Extracts relevant facts, evidence, contradictions, and uncertainties.

Role Inference Agent

Maintains and evaluates hypotheses about hidden identities.

Social Reasoning Agent

Models other players’ beliefs, relationships, influence, and likely intentions.

Strategist

Determines the most useful strategic objective given the current role and game state.

Decision Maker

Evaluates candidate actions and selects an appropriate action.

Speaker

Generates persuasive and strategically consistent natural-language communication.

Critic

Challenges assumptions, identifies weaknesses in proposed decisions, and suggests alternatives.

Validator

Checks action legality, consistency, and output format.

Potential architectures include:

* Single-agent reasoning with structured outputs.
* Multi-agent collaboration.
* Hierarchical agent architectures.
* Planner-executor architectures.
* Debate between competing hypotheses.
* Generator-critic architectures.
* Self-reflection and iterative refinement.
* Dynamic routing between specialized agents.
* Parallel generation and evaluation of candidate strategies.

These components do not necessarily require separate models.

Investigate whether additional reasoning stages or specialized agents can provide a competitive advantage within the available time and API budget.

5.8 Voting and Action Selection

Treat voting and other game actions as explicit strategic decisions.

Potential decision factors include:

* Current identity beliefs.
* Strength and reliability of evidence.
* Existing votes, if observable.
* Expected voting behavior.
* Probability of successfully eliminating a target.
* Remaining game rounds.
* Role-specific objectives.
* Consequences of alternative outcomes.
* Potential coordination with other players.
* Effects on public credibility.
* Effects on future faction winning probabilities.

Consider generating and comparing multiple candidate actions before selecting the final action.

For example, a werewolf facing an accusation against its teammate could evaluate:

Candidate A: Defend teammate
Candidate B: Redirect suspicion
Candidate C: Remain neutral
Candidate D: Vote against teammate

Each candidate may be evaluated according to:

Immediate strategic benefit
Expected future faction advantage
Probability of influencing the vote
Exposure risk
Credibility impact
Consistency with previous behavior

Explore explicit scoring, expected utility, counterfactual reasoning, or game-theoretic approaches where useful.

5.9 Game State Value Estimation

Consider estimating the strategic value of the current game state and possible future states.

Rather than evaluating an action solely by its immediate outcome, estimate how it affects the probability of the agent’s faction eventually winning.

Potential state variables include:

* Number of surviving villagers.
* Number of surviving werewolves.
* Number and identities of surviving special roles, where known.
* Remaining investigation opportunities.
* Publicly available information.
* Current voting coalitions.
* Credibility and influence of surviving players.
* Possible future elimination outcomes.

A conceptual decision rule is:

Action Value =
    Expected future faction winning probability
    given the current information and candidate action

Depending on the actual game mechanics, this could be approximated using:

* Deterministic game rules.
* Recursive probability calculations.
* Simplified game-theoretic models.
* Monte Carlo simulations.
* LLM-based strategic assessments.
* Hybrid mathematical and LLM-based evaluation.

Pay particular attention to endgame situations, where a single elimination may determine the winner.

5.10 Communication and Persuasion

Communication should serve a strategic purpose rather than simply responding to the latest message.

Potential communication objectives include:

* Gathering information.
* Testing another player’s claim.
* Highlighting contradictions.
* Defending against accusations.
* Sharing credible evidence.
* Coordinating votes.
* Influencing undecided players.
* Redirecting attention when appropriate.
* Establishing and maintaining credibility.

Consider the timing, content, and intended audience of each message.

Potential techniques include:

* Evidence-based persuasion.
* Targeted questioning.
* Comparing conflicting claims.
* Framing alternative explanations.
* Summarizing relevant evidence.
* Building consensus around a strategically useful vote.
* Anticipating objections.
* Adapting communication to the beliefs of specific players.

Avoid repetitive questioning, generic accusations, unsupported claims, and unnecessary communication.

The agent should consider whether speaking is strategically useful rather than assuming that every opportunity to communicate must be used.

5.11 Opponent Modeling

Investigate whether opponents exhibit systematic behavioral patterns.

Potential patterns include:

* Following majority opinions.
* Repeating accusations.
* Frequently changing voting intentions.
* Overreacting to recent messages.
* Ignoring earlier evidence.
* Using repetitive communication strategies.
* Responding predictably to accusations.
* Overvaluing apparent logical consistency.
* Treating confident statements as reliable evidence.
* Automatically trusting players who vote against revealed werewolves.

Explore how the agent can adapt its communication and decisions to different opponent behaviors.

Consider strategies specifically designed for games involving other LLM-based agents.

Treat these behavioral patterns as hypotheses rather than universal properties of LLM agents.

Avoid excessive dependence on the behavior of a single reference opponent.

5.12 Advanced Strategic Reasoning

Explore additional techniques that may provide a competitive advantage:

* Multi-step strategic planning.
* Counterfactual reasoning.
* Information-gain-based actions.
* Theory of mind.
* Modeling other players’ beliefs.
* Game-theoretic reasoning.
* Bayesian inference.
* Candidate action generation and ranking.
* Simulation of possible future game states.
* Self-critique and decision verification.
* Adaptive strategy selection.
* Dynamic allocation of reasoning effort.
* Learning from previous game failures, where permitted.

Feel free to propose additional techniques beyond those listed in this document.

6. Research-Inspired Strategies

6.1 Reference Paper

Shitong Wang, Optimal Strategy in Werewolf Game: A Game Theoretic Perspective.

arXiv identifier: 2408.17177.

The paper studies Werewolf strategies from a mathematical and game-theoretic perspective, including simplified game configurations, faction winning probabilities, and information revelation strategies.

Review the paper and determine which ideas are applicable to the actual competition environment.

6.2 Potential Applications

Research-inspired directions include:

* Estimating faction winning probabilities.
* Evaluating the strategic value of different game states.
* Optimizing information revelation by special roles.
* Strategic selection of night elimination targets.
* Bayesian reasoning under incomplete information.
* Evaluating actions according to long-term faction utility.
* Considering player-count configurations and endgame conditions.

The paper’s mathematical assumptions may differ from the actual tournament rules.

Do not directly apply theoretical strategies without checking their assumptions.

The detailed practical strategies in Section 5, including teammate sacrifice, credibility management, social reasoning, and multi-agent architectures, are proposed engineering extensions rather than necessarily results established by this paper.

6.3 Additional Research

Consider relevant research on:

* LLM agents playing Werewolf.
* Social deduction games.
* Multi-agent reasoning.
* Agent memory architectures.
* Theory of mind in LLMs.
* Strategic communication.
* Games with imperfect information.
* Deception detection and reasoning.
* Game-theoretic decision-making.

If existing research provides useful architectures or experimentally supported techniques, consider incorporating them into the agent.

7. Development Workflow

Initial Stage — Understand the Foundation

Inspect the existing repository and instructor-provided framework.

Document what has already been implemented, how the agent currently works, and where improvements can be integrated.

Preserve the original implementation and previous experimental work for reference.

V1 — Build a Strong Initial Agent

After understanding the existing foundation, design and implement a relatively complete and competitive first version.

V1 should not be a minimal or deliberately weak agent.

It should incorporate a coherent combination of the most promising capabilities identified in this document, such as:

* Reliable game state management.
* Effective memory.
* Evidence-based reasoning.
* Hidden-role inference.
* Role-specific strategies.
* Strategic communication.
* Intelligent voting and action selection.
* Long-term faction-oriented decision-making.
* Appropriate reasoning architecture.

If a multi-agent or other advanced architecture appears beneficial, it may be incorporated into V1.

The objective is to establish a strong foundation for subsequent improvements.

V2 and Beyond — Iterative Improvement

After V1 is operational, improve the agent incrementally.

Each subsequent version should focus on one major capability, architectural change, or strategic improvement.

Possible iterations include:

* Improving memory retrieval.
* Introducing probabilistic role inference.
* Improving voting decisions.
* Adding a specialized critic agent.
* Introducing multi-agent collaboration.
* Improving teammate sacrifice decisions.
* Improving credibility management.
* Introducing game state value estimation.
* Improving communication and persuasion.
* Introducing opponent modeling.
* Adding multi-step planning.
* Optimizing reasoning latency.

These are examples, not a fixed development sequence.

Choose the next improvement based on observed weaknesses, game results, promising ideas, and remaining development time.

Avoid introducing multiple unrelated major changes within the same iteration.

Lightweight Testing

After each iteration, run an appropriate number of test games or targeted checks.

Use available results and logs to determine:

* Whether the new functionality works as intended.
* Whether it introduces obvious problems.
* Whether the agent appears to perform better.
* Whether the improvement should be retained, revised, or reverted.

Extensive statistical experiments, formal ablation studies, and elaborate evaluation infrastructure are not required.

Prioritize efficient development and competitive performance.

Version Management

Preserve meaningful agent versions using Git or another suitable version-control mechanism.

Maintain a concise development log recording:

* Version.
* Main improvement.
* Motivation.
* Observed results.
* Known limitations.
* Potential next improvements.

The purpose is to keep development organized and prevent uncontrolled modifications.

8. Repository Organization

Organize the project in a modular and maintainable manner.

A possible structure is:

project/
├── agent/
│   ├── game_state.py
│   ├── memory.py
│   ├── evidence.py
│   ├── belief.py
│   ├── reasoning.py
│   ├── strategy.py
│   ├── decision.py
│   └── validation.py
├── prompts/
├── configs/
├── tests/
├── logs/
├── docs/
│   ├── CODEBASE_ANALYSIS.md
│   ├── ARCHITECTURE.md
│   └── DEVELOPMENT_LOG.md
├── AGENT_DEVELOPMENT_PLAN.md
└── README.md

Adapt the structure to the existing repository and chosen architecture.

Preserve instructor-required interfaces, entry points, and submission requirements.

Keep credentials and API keys out of version control.

9. Immediate Task

Begin by inspecting the existing repository and understanding the instructor-provided foundation.

Then:

1. Create a concise codebase analysis explaining the existing agent architecture, execution lifecycle, available capabilities, and competition constraints.
2. Identify which existing components can be reused and which should be improved or replaced.
3. Review the proposed strategies and relevant research.
4. Propose a strong initial agent architecture using the ideas described in this document and any additional techniques you consider promising.
5. Implement V1 as a functional, relatively complete, and competitive agent.
6. Verify that V1 operates correctly within the game environment.
7. Conduct initial test games where practical.
8. Document the implemented architecture, major design decisions, test observations, and promising directions for the next iteration.

You have flexibility in architectural design, implementation choices, and technical approaches.

The proposed strategies in this document are intended to inspire development, not restrict it.

Prioritize building an intelligent and competitive agent efficiently, while keeping the codebase understandable and maintainable.

After V1 is established, subsequent development should proceed through focused, version-by-version improvements.