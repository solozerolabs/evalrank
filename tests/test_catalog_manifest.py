import json
import sys
import unittest
from collections import Counter
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_SRC = REPO_ROOT / "packages" / "core" / "src"
sys.path.insert(0, str(CORE_SRC))

from evalrank_core.fixtures import sample_use_case_catalog  # noqa: E402


EXPECTED_CELL_IDS = (
    "coding-general",
    "function-calling",
    "mcp-tool-orchestration",
    "web-browsing",
    "computer-use",
    "deep-research",
    "customer-support",
    "enterprise-crm-workflow",
    "math-reasoning",
    "general-knowledge-qa",
    "rag-retrieval",
    "long-term-memory",
    "finance",
    "legal",
    "medical",
    "multilingual",
    "vision-multimodal",
    "coding-frontend",
    "sre-incident-response",
    "reasoning",
    "factuality",
    "professional-deliverable-creation",
    "computational-research-reproduction",
    "writing",
    "security-code-review",
    "code-review",
    "instruction-following",
    "content-safety-classification",
    "image-generation",
    "video-generation",
    "talking-avatar",
    "music-generation",
    "speech-to-speech",
    "text-to-speech",
    "speech-to-text",
    "web-search",
    "image-edit",
    "document-reading",
    "mesh-generation",
    "sound-generation",
    "reranking",
    "company-fit-decision",
    "coding-native",
    "design-taste",
    "quick-decision",
    "reference-motion",
)

EXPECTED_FAMILY_IDS = (
    "livecodebench",
    "aider-polyglot",
    "bigcodebench",
    "scicode",
    "swe-bench-live",
    "terminal-bench-2-1",
    "terminal-bench-4-0",
    "livebench-agentic-coding",
    "frontiercode",
    "swe-lancer",
    "swe-rebench",
    "liveswebench",
    "bfcl-v4",
    "complexfuncbench",
    "tau2-bench",
    "mcp-universe",
    "mcpmark",
    "mcp-bench",
    "tau3-banking-knowledge",
    "webarena-verified",
    "online-mind2web",
    "browsecomp-plus",
    "real-benchmark",
    "osworld-verified",
    "windowsagentarena",
    "androidworld",
    "screenspot-pro",
    "deepresearch-bench",
    "hle-with-tools",
    "futuresearch-drb",
    "tau-voice",
    "crmarena-pro-service",
    "crmarena-pro",
    "workarena-plus-plus",
    "theagentcompany",
    "gaia2-are",
    "matharena",
    "frontiermath-v2",
    "putnambench",
    "hle",
    "simpleqa-verified",
    "facts-parametric",
    "mmlu-pro",
    "facts-grounding-v2",
    "vectara-hhem",
    "aa-omniscience",
    "mteb-beir",
    "crag",
    "frames",
    "longmemeval",
    "locomo",
    "beam-memory",
    "vals-fab-v2",
    "finsearchcomp",
    "financebench",
    "legalbench",
    "vlair",
    "healthbench",
    "healthbench-professional",
    "medhelm",
    "global-mmlu",
    "mmlu-prox",
    "wmt24-plus-plus",
    "mmmu-pro",
    "mathvista",
    "video-mme",
    "webdev-arena",
    "design-arena",
    "swe-bench-multimodal",
    "itbench",
    "aiopslab",
    "sregym",
    "livebench-reasoning",
    "arc-agi-2",
    "swe-bench-verified",
    "swe-bench-pro",
    "steel-current-composites",
    "gdpval",
    "paperbench",
    "core-bench-reproducibility",
    "mcp-atlas",
    "browsecomp",
    "toolathlon",
    "agents-last-exam",
    "automationbench",
    "officeqa-pro",
    "finance-agent-v2",
    "deepswe",
    "mteb-eng-v2",
    "mteb-longembed",
    "mteb-followir",
    "mteb-rar-b",
    "mteb-multilingual-v2",
    "widesearch",
    "deepsearchqa",
    "gpqa-diamond",
    "profbench",
    "bixbench",
    "medxpertqa",
    "bbeh",
    "musr",
    "legalagentbench",
    "lmarena-creative-writing",
    "lmarena-instruction-following",
    "eqbench-creative-writing-v3",
    "deepsecbench-aa",
    "cwe-bench-aa",
    "cybergym-e2e-aa",
    "deepsecbench-aa-refusal",
    "macroscopebench-medium",
    "macroscopebench",
    "aa-ifbench",
    "evalrank-content-safety",
    "lmarena-non-english",
    "lmarena-vision",
    "lmarena-text-to-image",
    "lmarena-text-to-video",
    "lmarena-image-to-video",
    "evalrank-stylised-clip",
    "evalrank-talking-avatar",
    "music-arena-instrumental",
    "artificialanalysis-big-bench-audio",
    "artificialanalysis-full-duplex-bench",
    "artificialanalysis-tau-voice",
    "artificialanalysis-speech-arena",
    "aa-speech-to-text",
    "evalrank-web-search",
    "evalrank-document-reading",
    "lmarena-text-factuality",
    "evalrank-site-translation",
    "aa-intelligence-index-cost-per-task",
    "ugi-refusal",
    "lmarena-image-edit",
    "evalrank-mesh-generation",
    "evalrank-sound-generation",
    "evalrank-reranking",
    "evalrank-company-fit",
    "design-arena-android",
    "design-arena-react-native",
    "evalrank-design-taste",
    "evalrank-design-calista",
    "evalrank-quick-decision",
    "evalrank-reference-motion",
    "lmarena-video-edit",
)

# MTEB families expose an embedder feed (a retrieval component) rather than a
# single ``-discovery`` feed. Their cross-encoder sections score no reranker
# OpenRouter serves, so rerankers rank on EvalRank's own reranking board.
_MTEB_FAMILY_IDS = (
    "mteb-beir",
    "mteb-eng-v2",
    "mteb-longembed",
    "mteb-followir",
    "mteb-rar-b",
    "mteb-multilingual-v2",
)

# A benchmark whose scores are also published as a search configuration carries
# that second feed alongside its own ``-discovery`` feed. The configuration feed
# is a distinct ranking identity — it resolves to ``system_configuration`` while
# the discovery feed does not — and is never a duplicate of the same one. A
# second source that resolves to an identity a family already carries earns a
# provenance source, not a feed row.
_AGGREGATED_FAMILY_FEEDS = {
    "browsecomp": ("browsecomp-discovery", "browsecomp-openrouter-search"),
    "hle-with-tools": (
        "hle-with-tools-discovery",
        "hle-with-tools-openrouter-search",
    ),
    "widesearch": ("widesearch-discovery", "widesearch-openrouter-search"),
    "deepsearchqa": (
        "deepsearchqa-discovery",
        "deepsearchqa-openrouter-search",
    ),
}

# A family whose original board is withdrawn in favour of a second source for the
# same identity keeps the quarantined feed (its evidence stays attributable) beside
# the replacement feed. Terminal-Bench 4.0: the vendor-submitted Hub board mixes
# four harnesses; the Vals AI board runs every model under one fixed harness.
_REPLACED_SOURCE_FAMILY_FEEDS = {
    "terminal-bench-4-0": (
        "terminal-bench-4-0-discovery",
        "terminal-bench-4-0-vals-discovery",
    ),
}

EXPECTED_FEED_IDS = tuple(
    feed_id
    for family_id in EXPECTED_FAMILY_IDS
    for feed_id in {
        "itbench": ("itbench-discovery", "itbench-aa-discovery"),
        "paperbench": ("paperbench-full-discovery",),
        # Artificial Analysis data carried by the Benchmark Heaven API transport.
        "aa-omniscience": ("aa-omniscience-benchmarkheaven-discovery",),
        "aa-ifbench": ("aa-ifbench-benchmarkheaven-discovery",),
        "aa-intelligence-index-cost-per-task": (
            "aa-intelligence-index-cost-per-task-benchmarkheaven-discovery",
        ),
        "evalrank-content-safety": ("evalrank-content-safety-board-discovery",),
        "evalrank-web-search": ("evalrank-web-search-board-discovery",),
        "evalrank-document-reading": ("evalrank-document-reading-board-discovery",),
        "evalrank-site-translation": ("evalrank-site-translation-board-discovery",),
        "evalrank-stylised-clip": ("evalrank-stylised-clip-board-discovery",),
        "evalrank-talking-avatar": ("evalrank-talking-avatar-board-discovery",),
        "evalrank-mesh-generation": ("evalrank-mesh-generation-board-discovery",),
        "evalrank-sound-generation": ("evalrank-sound-generation-board-discovery",),
        "evalrank-reranking": ("evalrank-reranking-board-discovery",),
        "evalrank-company-fit": ("evalrank-company-fit-board-discovery",),
        "evalrank-quick-decision": ("evalrank-quick-decision-board-discovery",),
        "evalrank-reference-motion": ("evalrank-reference-motion-board-discovery",),
        "music-arena-instrumental": ("music-arena-instrumental-discovery",),
        "artificialanalysis-big-bench-audio": ("artificialanalysis-big-bench-audio-discovery",),
        "artificialanalysis-full-duplex-bench": ("artificialanalysis-full-duplex-bench-discovery",),
        "artificialanalysis-tau-voice": ("artificialanalysis-tau-voice-discovery",),
        "core-bench-reproducibility": (
            "core-bench-v1-1-mainline-discovery",
            "core-bench-v1-1-ood-discovery",
        ),
        **{
            fam: (f"{fam}-embedding-discovery",)
            for fam in _MTEB_FAMILY_IDS
        },
        **_AGGREGATED_FAMILY_FEEDS,
        **_REPLACED_SOURCE_FAMILY_FEEDS,
    }.get(family_id, (f"{family_id}-discovery",))
)

# Cost feeds price a fixed suite per configuration; they bind no cell and no
# ranking group, never rank, and carry a lower-is-better metric.
COST_FEED_IDS = frozenset({"aa-intelligence-index-cost-per-task-benchmarkheaven-discovery"})

# Exact ranking identities project into the deliberately smaller public catalog
# ontology. A system is public-facing as either a tool or agent depending on the
# cell; unresolved identities cannot make a compatibility claim.
PUBLIC_ENTITY_KINDS_BY_CONFIGURATION_KIND = {
    "model_configuration": frozenset({"model"}),
    "agent_system": frozenset({"agent"}),
    "component_configuration": frozenset({"tool"}),
    "system_configuration": frozenset({"tool", "agent"}),
    "arena_system": frozenset({"model", "agent"}),
}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def manifest() -> dict:
    return load_json(REPO_ROOT / "catalog" / "manifest.json")


def derived_family_state(feeds: list[dict]) -> str:
    states = {feed["state"] for feed in feeds}
    if "active" in states:
        return "active"
    if "shadow" in states:
        return "shadow"
    if "discovered" in states:
        return "discovered"
    return "quarantined"


def manifest_semantic_errors(payload: dict) -> list[str]:
    errors: list[str] = []
    cell_ids = {row["cell_id"] for row in payload["cells"]}
    cell_by_id = {row["cell_id"]: row for row in payload["cells"]}
    group_by_id = {
        row["ranking_group_id"]: row for row in payload["ranking_groups"]
    }
    family_by_id = {
        row["benchmark_family_id"]: row for row in payload["benchmark_families"]
    }

    for group in payload["ranking_groups"]:
        if group["cell_id"] not in cell_ids:
            errors.append(
                f"ranking group {group['ranking_group_id']} references unknown cell "
                f"{group['cell_id']}"
            )
        elif (
            group["state"] == "active"
            and cell_by_id[group["cell_id"]]["state"] != "active"
        ):
            errors.append(
                f"active ranking group {group['ranking_group_id']} cell is not active"
            )
        elif group["entity_kind"] != "unresolved":
            compatible_public_kinds = PUBLIC_ENTITY_KINDS_BY_CONFIGURATION_KIND[
                group["entity_kind"]
            ]
            declared_public_kinds = set(
                cell_by_id[group["cell_id"]]["entity_kinds"]
            )
            if declared_public_kinds.isdisjoint(compatible_public_kinds):
                errors.append(
                    f"ranking group {group['ranking_group_id']} entity kind "
                    f"{group['entity_kind']} is absent from its cell's public ontology"
                )
        # v2: publication is decoupled from validation. An active (published) group
        # no longer must carry a validated top-set overlap; its eligibility fields
        # report the real (often explorer/unvalidated) evidence.

    for family in payload["benchmark_families"]:
        unknown_cells = set(family["candidate_cells"]) - cell_ids
        if unknown_cells:
            errors.append(
                f"benchmark family {family['benchmark_family_id']} references unknown cells "
                f"{sorted(unknown_cells)}"
            )
        if family["state"] == "active":
            if "unresolved" in family["entity_kinds"]:
                errors.append(
                    f"active benchmark family {family['benchmark_family_id']} "
                    "has unresolved entity identity"
                )
            # v2: publication decoupled from validation. An active family keeps its
            # real rank_eligible_count / correlation_status / correlated_family_group
            # (often null/unknown); these no longer gate publication.

    for feed in payload["feeds"]:
        family = family_by_id.get(feed["benchmark_family_id"])
        if family is None:
            errors.append(
                f"feed {feed['feed_id']} references unknown family "
                f"{feed['benchmark_family_id']}"
            )
            continue
        if feed["state"] == "active" and feed["entity_kind"] == "unresolved":
            errors.append(f"active feed {feed['feed_id']} has unresolved identity")
        if feed["state"] in {"active", "shadow"} and feed["metric_direction"] not in {
            "higher",
            "lower",
        }:
            errors.append(
                f"implemented feed {feed['feed_id']} has no metric direction"
            )
        if feed["state"] == "discovered" and feed["metric_direction"] is not None:
            errors.append(
                f"discovered feed {feed['feed_id']} claims an unverified metric direction"
            )
        if feed["state"] != "active" and feed["rank_eligible_count"] is not None:
            errors.append(
                f"non-active feed {feed['feed_id']} claims rank-eligible observations"
            )
        if not feed["candidate_cells"] and (
            feed["ranking_group_ids"] or feed["metric_direction"] != "lower"
        ):
            errors.append(
                f"cost feed {feed['feed_id']} must bind no ranking group and be lower-is-better"
            )
        if feed["candidate_cells"] and not feed["ranking_group_ids"]:
            errors.append(f"feed {feed['feed_id']} binds cells but no ranking group")
        if feed["candidate_cells"] != family["candidate_cells"]:
            errors.append(
                f"feed {feed['feed_id']} candidate cells differ from family "
                f"{family['benchmark_family_id']}"
            )
        feed_kind_is_family_candidate = (
            feed["entity_kind"] in family["entity_kinds"]
            or (
                feed["entity_kind"] == "unresolved"
                and len(family["entity_kinds"]) > 1
            )
        )
        if not feed_kind_is_family_candidate:
            errors.append(
                f"feed {feed['feed_id']} entity kind is absent from family "
                f"{family['benchmark_family_id']}"
            )
        if (
            feed["lineage"]["correlated_family_group"]
            != family["correlated_family_group"]
        ):
            errors.append(
                f"feed {feed['feed_id']} correlation group differs from family "
                f"{family['benchmark_family_id']}"
            )

        expected_group_ids = {
            group["ranking_group_id"]
            for group in payload["ranking_groups"]
            if group["cell_id"] in feed["candidate_cells"]
            and group["entity_kind"] == feed["entity_kind"]
            and group["interaction_policy"] == feed["interaction_policy"]
            and group["configuration_passport_class"]
            == feed["configuration_passport_class"]
        }
        actual_group_ids = set(feed["ranking_group_ids"])
        if actual_group_ids != expected_group_ids:
            errors.append(
                f"feed {feed['feed_id']} ranking groups do not match its identity"
            )
        unknown_group_ids = actual_group_ids - set(group_by_id)
        if unknown_group_ids:
            errors.append(
                f"feed {feed['feed_id']} references unknown ranking groups "
                f"{sorted(unknown_group_ids)}"
            )

    feeds_by_family = {
        family_id: [
            feed
            for feed in payload["feeds"]
            if feed["benchmark_family_id"] == family_id
        ]
        for family_id in family_by_id
    }
    for family_id, family_feeds in feeds_by_family.items():
        if not family_feeds:
            continue
        expected_state = derived_family_state(family_feeds)
        if family_by_id[family_id]["state"] != expected_state:
            errors.append(
                f"benchmark family {family_id} state is not the derived feed aggregate"
            )

    active_group_cell_ids = {
        group["cell_id"]
        for group in payload["ranking_groups"]
        if group["state"] == "active"
    }
    for cell in payload["cells"]:
        if cell["state"] == "active" and cell["cell_id"] not in active_group_cell_ids:
            errors.append(
                f"active cell {cell['cell_id']} has no active ranking group"
            )

    # v2: publication decoupled from validation. An active (published) group no
    # longer requires a validated top-set gate or a minimum number of independent
    # validated families; explorer-claim groups publish their real evidence and
    # disclose gaps rather than being withheld.

    return errors


class CatalogManifestTests(unittest.TestCase):
    def test_catalog_readme_documents_portable_aggregation_vectors(self):
        text = (REPO_ROOT / "catalog" / "README.md").read_text(encoding="utf-8")

        for phrase in (
            "aggregation-vectors.json",
            "post-admission",
            "identical-mirror",
            "semantic observation",
            "conflict",
            "metric_direction",
            "must never infer direction",
        ):
            self.assertIn(phrase, text)

    def test_manifest_has_unique_cells_ranking_groups_families_and_feeds(self):
        payload = manifest()

        self.assertEqual("evalrank_manifest", payload["object"])
        self.assertEqual("1", payload["schema_version"])
        self.assertEqual("2026-12-31.1", payload["manifest_version"])
        for key, id_key in (
            ("cells", "cell_id"),
            ("ranking_groups", "ranking_group_id"),
            ("benchmark_families", "benchmark_family_id"),
            ("feeds", "feed_id"),
        ):
            with self.subTest(key=key):
                ids = [row[id_key] for row in payload[key]]
                self.assertEqual(len(ids), len(set(ids)))

    def test_terminal_bench_feed_uses_the_composite_adapter_contract(self):
        payload = manifest()
        feed = next(
            row for row in payload["feeds"]
            if row["feed_id"] == "terminal-bench-2-1-discovery"
        )

        self.assertEqual(
            "terminal-bench-2-1-official-hub-repository-v1",
            feed["adapter_id"],
        )
        self.assertEqual(["coding-general"], feed["candidate_cells"])
        self.assertTrue(feed["retention"]["store_artifact_bytes"])

    def test_terminal_bench_4_0_feed_mirrors_2_1_governance_on_the_board_adapter(self):
        payload = manifest()
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        hub = feeds["terminal-bench-4-0-discovery"]
        previous = feeds["terminal-bench-2-1-discovery"]

        self.assertEqual("terminal-bench-4-0-official-hub-board-v1", hub["adapter_id"])
        # 2026-09-28 audit: the vendor-submitted Hub board is replaced by the Vals board.
        self.assertEqual("quarantined", hub["state"])
        self.assertIn("4 different harnesses", hub["quarantine_reason"])
        self.assertEqual("quarantined", previous["state"])
        for key in (
            "metric_direction",
            "candidate_cells",
            "entity_kind",
            "interaction_policy",
            "configuration_passport_class",
            "rights",
            "cadence",
            "retention",
            "ranking_group_ids",
        ):
            with self.subTest(key=key):
                self.assertEqual(previous[key], hub[key])
        # One benchmark lineage: both versions count as one independent family.
        self.assertEqual(
            previous["lineage"]["correlated_family_group"],
            hub["lineage"]["correlated_family_group"],
        )

    def test_terminal_bench_4_0_vals_feed_replaces_the_hub_board_in_one_identity(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        vals = feeds["terminal-bench-4-0-vals-discovery"]
        hub = feeds["terminal-bench-4-0-discovery"]

        self.assertEqual("terminal-bench-4-0", vals["benchmark_family_id"])
        self.assertEqual("terminal-bench-4-0-vals-page-v1", vals["adapter_id"])
        self.assertEqual("active", vals["state"])
        # The family stays active through the replacement feed.
        self.assertEqual("active", families["terminal-bench-4-0"]["state"])
        self.assertIsNone(families["terminal-bench-4-0"]["quarantine_reason"])
        # A model under one fixed harness (Terminus 2) is an agent system, exactly
        # like the Hub board and LiveBench's fixed-harness agentic coding board.
        for key in (
            "metric_direction",
            "candidate_cells",
            "entity_kind",
            "interaction_policy",
            "configuration_passport_class",
            "rights",
            "cadence",
            "retention",
            "lineage",
            "ranking_group_ids",
        ):
            with self.subTest(key=key):
                self.assertEqual(hub[key], vals[key])

    def test_livebench_agentic_coding_feed_mirrors_reasoning_governance(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        current = feeds["livebench-agentic-coding-discovery"]
        reasoning = feeds["livebench-reasoning-discovery"]

        self.assertEqual("livebench-agentic-coding", current["benchmark_family_id"])
        self.assertEqual("active", families["livebench-agentic-coding"]["state"])
        self.assertEqual("active", current["state"])
        # One LiveBench adapter reads the same release artifact pair; the feed picks the category.
        self.assertEqual(reasoning["adapter_id"], current["adapter_id"])
        self.assertEqual("livebench-official-html-artifact-set-v2", current["adapter_id"])
        for key in ("metric_direction", "rights", "cadence", "retention"):
            with self.subTest(key=key):
                self.assertEqual(reasoning[key], current[key])
        # Both LiveBench feeds are scheduler-refreshable: validated periodic cadence
        # (14d stale / 90d stop recommending, measured from the last successful
        # re-verification), retained bytes, and per-category declared lineage.
        for feed in (reasoning, current):
            family_id = feed["benchmark_family_id"]
            with self.subTest(feed_id=feed["feed_id"]):
                self.assertEqual("allowed", feed["rights"]["artifact_retention"])
                self.assertEqual(
                    {
                        "status": "validated",
                        "mode": "periodic",
                        "stale_after_seconds": 1_209_600,
                        "stop_recommending_after_seconds": 7_776_000,
                        "as_of": None,
                        "upstream_version": None,
                    },
                    feed["cadence"],
                )
                self.assertTrue(feed["retention"]["store_artifact_bytes"])
                self.assertEqual(
                    {
                        "validation_status": "declared",
                        "task_lineage_id": f"{family_id}-tasks",
                        "environment_lineage_id": f"{family_id}-environments",
                        "grader_lineage_id": f"{family_id}-graders",
                        "correlation_status": "unknown",
                        "correlated_family_group": None,
                    },
                    feed["lineage"],
                )
        self.assertEqual(["coding-general"], current["candidate_cells"])
        self.assertEqual("agent_system", current["entity_kind"])
        self.assertEqual("agentic", current["interaction_policy"])
        self.assertEqual("agent-system-v1", current["configuration_passport_class"])
        self.assertEqual(
            ["rg-coding-general-agent-system-agentic-agent-system-v1"],
            current["ranking_group_ids"],
        )

    def test_2026_09_28_audit_feeds_are_scheduler_refreshable(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        expected = {
            "lmarena-instruction-following-discovery": (
                "lmarena-instruction-following-hf-parquet-v1",
                "rg-writing-arena-system-crowd-pairwise-arena-system-v1",
            ),
            "eqbench-creative-writing-v3-discovery": (
                "eqbench-creative-writing-v3-js-csv-v1",
                "rg-writing-model-configuration-direct-prompt-model-configuration-v1",
            ),
            "terminal-bench-4-0-vals-discovery": (
                "terminal-bench-4-0-vals-page-v1",
                "rg-coding-general-agent-system-agentic-agent-system-v1",
            ),
            "swe-rebench-discovery": (
                "swe-rebench-page-v1",
                "rg-coding-general-agent-system-agentic-agent-system-v1",
            ),
            "frontiercode-discovery": (
                "frontiercode-epoch-hub-csv-v1",
                "rg-coding-general-agent-system-agentic-agent-system-v1",
            ),
            "toolathlon-discovery": (
                "toolathlon-verified-md-table-v1",
                "rg-mcp-tool-orchestration-agent-system-agentic-agent-system-v1",
            ),
            "tau3-banking-knowledge-discovery": (
                "tau2-bench-submissions-json-banking-v1",
                "rg-mcp-tool-orchestration-agent-system-agentic-agent-system-v1",
            ),
            "facts-grounding-v2-discovery": (
                "facts-grounding-v2-kaggle-json-v1",
                "rg-factuality-model-configuration-direct-prompt-model-configuration-v1",
            ),
            "vectara-hhem-discovery": (
                "vectara-hhem-readme-table-v1",
                "rg-factuality-model-configuration-direct-prompt-model-configuration-v1",
            ),
        }

        for feed_id, (adapter_id, group_id) in expected.items():
            feed = feeds[feed_id]
            with self.subTest(feed_id=feed_id):
                self.assertEqual(adapter_id, feed["adapter_id"])
                self.assertEqual("active", feed["state"])
                self.assertEqual("active", families[feed["benchmark_family_id"]]["state"])
                self.assertEqual("higher", feed["metric_direction"])
                self.assertIn(group_id, feed["ranking_group_ids"])
                self.assertEqual("approved", feed["rights"]["status"])
                self.assertEqual("allowed", feed["rights"]["artifact_retention"])
                self.assertEqual(
                    {
                        "status": "validated",
                        "mode": "periodic",
                        "stale_after_seconds": 1_209_600,
                        "stop_recommending_after_seconds": 7_776_000,
                        "as_of": None,
                        "upstream_version": None,
                    },
                    feed["cadence"],
                )
                self.assertEqual(
                    {"store_artifact_bytes": True, "maximum_days": None},
                    feed["retention"],
                )
                self.assertEqual("declared", feed["lineage"]["validation_status"])
                for key in ("task_lineage_id", "environment_lineage_id", "grader_lineage_id"):
                    self.assertTrue(feed["lineage"][key])

        # The instruction-following view mirrors the creative-writing feed's source rights.
        self.assertEqual(
            feeds["lmarena-creative-writing-discovery"]["rights"],
            feeds["lmarena-instruction-following-discovery"]["rights"],
        )
        self.assertEqual(
            feeds["hle-discovery"]["rights"], feeds["frontiercode-discovery"]["rights"]
        )
        self.assertEqual(
            feeds["tau2-bench-discovery"]["rights"],
            feeds["tau3-banking-knowledge-discovery"]["rights"],
        )
        self.assertEqual(
            ["judge-self-preference"],
            families["eqbench-creative-writing-v3"]["research_flags"],
        )
        creative = feeds["lmarena-creative-writing-discovery"]
        self.assertEqual("quarantined", creative["state"])
        self.assertIn("instruction_following at only 0.69", creative["quarantine_reason"])
        self.assertEqual(
            creative["quarantine_reason"],
            families["lmarena-creative-writing"]["quarantine_reason"],
        )
        # HLE left factuality in the 2026-09-28 audit and stays out. SimpleQA Verified
        # returned on 2026-10-31: factuality covers grounded and parametric factual recall.
        factuality_group = "rg-factuality-model-configuration-direct-prompt-model-configuration-v1"
        self.assertEqual(
            ["general-knowledge-qa", "reasoning"], families["hle"]["candidate_cells"]
        )
        self.assertNotIn("factuality", feeds["hle-discovery"]["candidate_cells"])
        self.assertNotIn(factuality_group, feeds["hle-discovery"]["ranking_group_ids"])
        simpleqa = feeds["simpleqa-verified-discovery"]
        self.assertEqual(
            ["factuality", "general-knowledge-qa"],
            families["simpleqa-verified"]["candidate_cells"],
        )
        self.assertEqual(families["simpleqa-verified"]["candidate_cells"], simpleqa["candidate_cells"])
        self.assertEqual(
            [
                factuality_group,
                "rg-general-knowledge-qa-model-configuration-direct-prompt-model-configuration-v1",
            ],
            simpleqa["ranking_group_ids"],
        )
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and factuality_group in row["ranking_group_ids"]
        }
        self.assertEqual(
            {
                "facts-grounding-v2",
                "vectara-hhem",
                "aa-omniscience",
                "simpleqa-verified",
            },
            bound,
        )

    def test_2026_10_29_lmarena_arena_feeds_mirror_instruction_following(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        template_family = families["lmarena-instruction-following"]
        template_feed = feeds["lmarena-instruction-following-discovery"]
        template_group = groups["rg-writing-arena-system-crowd-pairwise-arena-system-v1"]
        expected = {
            # family: (cell, correlated-family group)
            # non_english tags battles from the text arena's one vote pool; the
            # vision and text-factuality leaderboards are separate battles.
            "lmarena-non-english": ("multilingual", "lmarena-creative-writing"),
            "lmarena-vision": ("vision-multimodal", "lmarena-vision"),
            "lmarena-text-to-image": ("image-generation", "lmarena-text-to-image"),
            "lmarena-text-to-video": ("video-generation", "lmarena-text-to-video"),
            "lmarena-image-to-video": ("video-generation", "lmarena-image-to-video"),
            "lmarena-video-edit": ("reference-motion", "lmarena-video-edit"),
            "lmarena-text-factuality": ("factuality", "lmarena-text-factuality"),
        }
        for family_id, (cell_id, correlated) in expected.items():
            family = families[family_id]
            feed = feeds[f"{family_id}-discovery"]
            group_id = f"rg-{cell_id}-arena-system-crowd-pairwise-arena-system-v1"
            group = groups[group_id]
            with self.subTest(family_id=family_id):
                self.assertEqual(f"{family_id}-hf-parquet-v1", feed["adapter_id"])
                self.assertEqual([cell_id], family["candidate_cells"])
                self.assertEqual([cell_id], feed["candidate_cells"])
                self.assertEqual([group_id], feed["ranking_group_ids"])
                self.assertEqual(correlated, family["correlated_family_group"])
                self.assertEqual(correlated, feed["lineage"]["correlated_family_group"])
                for key in ("entity_kinds", "state", "correlation_status", "research_flags"):
                    self.assertEqual(template_family[key], family[key])
                for key in (
                    "metric_direction",
                    "entity_kind",
                    "interaction_policy",
                    "configuration_passport_class",
                    "state",
                    "rights",
                    "cadence",
                    "retention",
                ):
                    self.assertEqual(template_feed[key], feed[key])
                self.assertEqual(
                    {
                        "validation_status": "declared",
                        "task_lineage_id": f"{family_id}-tasks",
                        "environment_lineage_id": f"{family_id}-environments",
                        "grader_lineage_id": f"{family_id}-graders",
                        "correlation_status": "declared",
                        "correlated_family_group": correlated,
                    },
                    feed["lineage"],
                )
                self.assertEqual(cell_id, group["cell_id"])
                for key in (
                    "entity_kind",
                    "interaction_policy",
                    "configuration_passport_class",
                    "state",
                    "claim_ceiling",
                    "eligibility",
                ):
                    self.assertEqual(template_group[key], group[key])
        # The per-language text-arena slices of the non_english pool stay out.
        self.assertFalse(
            any(
                family_id.startswith("lmarena-") and family_id.endswith(("chinese", "japanese"))
                for family_id in families
            )
        )

    def test_aa_omniscience_benchmarkheaven_feed_is_scheduler_refreshable(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        family = families["aa-omniscience"]
        feed = feeds["aa-omniscience-benchmarkheaven-discovery"]
        cells = ["factuality", "general-knowledge-qa"]

        self.assertEqual("AA-Omniscience (Artificial Analysis)", family["display_name"])
        self.assertEqual("active", family["state"])
        self.assertEqual(cells, family["candidate_cells"])
        self.assertEqual(["model_configuration"], family["entity_kinds"])
        self.assertEqual([], family["research_flags"])
        self.assertEqual("aa-omniscience", feed["benchmark_family_id"])
        self.assertEqual("benchmarkheaven-api-json-v1", feed["adapter_id"])
        self.assertEqual("active", feed["state"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual(cells, feed["candidate_cells"])
        # Calibrated abstention joins the existing model-configuration groups of
        # both cells, exactly as FACTS Grounding v2 joined factuality.
        self.assertEqual(
            [
                "rg-factuality-model-configuration-direct-prompt-model-configuration-v1",
                "rg-general-knowledge-qa-model-configuration-direct-prompt-model-configuration-v1",
            ],
            feed["ranking_group_ids"],
        )
        for key in (
            "entity_kind",
            "interaction_policy",
            "configuration_passport_class",
            "cadence",
            "retention",
        ):
            with self.subTest(key=key):
                self.assertEqual(feeds["facts-grounding-v2-discovery"][key], feed[key])
        # Aggregator transport: the data view ships no harness code; the
        # Artificial Analysis data rights rest on the 2026-09-28 Rights B ruling.
        self.assertEqual(
            {
                "status": "approved",
                "harness_code_license": "not-applicable-api-data-view",
                "task_data_license": None,
                "commercial_use": "allowed",
                "result_redistribution": "allowed",
                "trajectory_redistribution": "allowed",
                "environment_terms": "allowed",
                "artifact_retention": "allowed",
                "derived_score_publication": "allowed",
            },
            feed["rights"],
        )
        self.assertEqual(
            {
                "validation_status": "declared",
                "task_lineage_id": "aa-omniscience-tasks",
                "environment_lineage_id": "aa-omniscience-environments",
                "grader_lineage_id": "aa-omniscience-graders",
                "correlation_status": "unknown",
                "correlated_family_group": None,
            },
            feed["lineage"],
        )

    def test_aa_cost_per_task_is_a_cost_family_that_ranks_no_cell(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        family = families["aa-intelligence-index-cost-per-task"]
        feed = feeds["aa-intelligence-index-cost-per-task-benchmarkheaven-discovery"]
        omniscience = feeds["aa-omniscience-benchmarkheaven-discovery"]

        # The only cost family: no cell, no ranking group, lower is better.
        self.assertEqual(
            [family["benchmark_family_id"]],
            [row["benchmark_family_id"] for row in payload["benchmark_families"] if not row["candidate_cells"]],
        )
        self.assertEqual(COST_FEED_IDS, {row["feed_id"] for row in payload["feeds"] if not row["candidate_cells"]})
        self.assertEqual("active", family["state"])
        self.assertEqual([], family["candidate_cells"])
        self.assertEqual(["model_configuration"], family["entity_kinds"])
        self.assertEqual([], family["research_flags"])
        self.assertEqual("unknown", family["correlation_status"])
        self.assertEqual("active", feed["state"])
        self.assertEqual("lower", feed["metric_direction"])
        self.assertEqual("benchmarkheaven-api-json-v1", feed["adapter_id"])
        self.assertEqual([], feed["candidate_cells"])
        self.assertEqual([], feed["ranking_group_ids"])
        # Same transport, identity, rights and refresh schedule as AA-Omniscience.
        for key in (
            "entity_kind",
            "interaction_policy",
            "configuration_passport_class",
            "rights",
            "cadence",
            "retention",
        ):
            with self.subTest(key=key):
                self.assertEqual(omniscience[key], feed[key])
        self.assertEqual("validated", feed["cadence"]["status"])
        self.assertEqual("periodic", feed["cadence"]["mode"])
        self.assertEqual(
            {
                "validation_status": "declared",
                "task_lineage_id": "aa-intelligence-index-cost-per-task-tasks",
                "environment_lineage_id": "aa-intelligence-index-cost-per-task-environments",
                "grader_lineage_id": "aa-intelligence-index-cost-per-task-graders",
                "correlation_status": "unknown",
                "correlated_family_group": None,
            },
            feed["lineage"],
        )

        # The schema states the same guard: empty cells require no groups and "lower".
        schema = load_json(REPO_ROOT / "schemas" / "evalrank-manifest.schema.json")
        guard = schema["$defs"]["Feed"]["allOf"][-1]
        self.assertEqual(
            {"type": "array", "maxItems": 0}, guard["if"]["properties"]["candidate_cells"]
        )
        self.assertEqual(
            {
                "ranking_group_ids": {"type": "array", "maxItems": 0},
                "metric_direction": {"const": "lower"},
            },
            guard["then"]["properties"],
        )
        self.assertEqual(
            {"ranking_group_ids": {"type": "array", "minItems": 1}}, guard["else"]["properties"]
        )

    def test_security_code_review_binds_only_the_review_shaped_aa_boards(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        group = "rg-security-code-review-agent-system-agentic-agent-system-v1"
        expected = {
            "deepsecbench-aa": ("active", "higher"),
            "cwe-bench-aa": ("active", "higher"),
            # Ingested and published as exploratory evidence, never ranked: a crash
            # proof-of-concept is not code review, and a refusal rate is a veto input.
            "cybergym-e2e-aa": ("shadow", "higher"),
            "deepsecbench-aa-refusal": ("shadow", "lower"),
        }
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "security-code-review" in row["candidate_cells"]
        }
        self.assertEqual({"deepsecbench-aa", "cwe-bench-aa"}, bound)
        for family_id, (state, direction) in expected.items():
            with self.subTest(family_id=family_id):
                family = families[family_id]
                feed = feeds[f"{family_id}-discovery"]
                self.assertEqual(state, family["state"])
                self.assertEqual(state, feed["state"])
                self.assertEqual(direction, feed["metric_direction"])
                self.assertEqual(["security-code-review"], feed["candidate_cells"])
                self.assertEqual([group], feed["ranking_group_ids"])
                self.assertEqual("artificialanalysis-eval-page-flight-v1", feed["adapter_id"])
                self.assertEqual(
                    ("agent_system", "agentic", "agent-system-v1"),
                    (
                        feed["entity_kind"],
                        feed["interaction_policy"],
                        feed["configuration_passport_class"],
                    ),
                )
                self.assertEqual("approved", feed["rights"]["status"])
                self.assertTrue(
                    all(
                        feed["rights"][axis] == "allowed"
                        for axis in (
                            "commercial_use",
                            "result_redistribution",
                            "trajectory_redistribution",
                            "environment_terms",
                            "artifact_retention",
                            "derived_score_publication",
                        )
                    )
                )
                self.assertEqual(
                    feeds["aa-omniscience-benchmarkheaven-discovery"]["cadence"],
                    feed["cadence"],
                )
                self.assertTrue(feed["retention"]["store_artifact_bytes"])
                self.assertEqual("declared", feed["lineage"]["validation_status"])

    def test_mcp_tool_orchestration_gains_the_zapier_automationbench_board(self):
        payload = manifest()
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        group = "rg-mcp-tool-orchestration-agent-system-agentic-agent-system-v1"
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "mcp-tool-orchestration" in row["candidate_cells"]
        }
        # MCP-Atlas, Toolathlon and tau3 banking_knowledge stopped scoring new releases in
        # September 2026; Zapier keeps its first-party AutomationBench board current.
        self.assertEqual(
            {"mcp-atlas", "toolathlon", "tau3-banking-knowledge", "automationbench"}, bound
        )
        feed = feeds["automationbench-discovery"]
        self.assertEqual("automationbench-zapier-board-module-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertIn(group, feed["ranking_group_ids"])
        self.assertEqual(
            ("agent_system", "agentic", "agent-system-v1"),
            (feed["entity_kind"], feed["interaction_policy"], feed["configuration_passport_class"]),
        )
        self.assertEqual("approved", feed["rights"]["status"])
        self.assertEqual(
            ("validated", "periodic", 1209600, 7776000),
            (
                feed["cadence"]["status"],
                feed["cadence"]["mode"],
                feed["cadence"]["stale_after_seconds"],
                feed["cadence"]["stop_recommending_after_seconds"],
            ),
        )
        self.assertTrue(feed["retention"]["store_artifact_bytes"])
        self.assertEqual("declared", feed["lineage"]["validation_status"])

    def test_code_review_ranks_only_the_medium_effort_macroscopebench_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        group = "rg-code-review-agent-system-agentic-agent-system-v1"
        # One board, two families: the medium-effort rows rank the cell; every
        # configuration (model x reasoning effort) is published as shadow evidence,
        # because pooling efforts would rank each model at its best effort.
        expected = {
            "macroscopebench-medium": "active",
            "macroscopebench": "shadow",
        }
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "code-review" in row["candidate_cells"]
        }
        self.assertEqual({"macroscopebench-medium"}, bound)
        for family_id, state in expected.items():
            with self.subTest(family_id=family_id):
                family = families[family_id]
                feed = feeds[f"{family_id}-discovery"]
                self.assertEqual(state, family["state"])
                self.assertEqual(state, feed["state"])
                self.assertEqual("higher", feed["metric_direction"])
                self.assertEqual(["code-review"], feed["candidate_cells"])
                self.assertEqual([group], feed["ranking_group_ids"])
                self.assertEqual("macroscope-benchmark-html-table-v1", feed["adapter_id"])
                self.assertEqual(
                    ("agent_system", "agentic", "agent-system-v1"),
                    (
                        feed["entity_kind"],
                        feed["interaction_policy"],
                        feed["configuration_passport_class"],
                    ),
                )
                self.assertEqual("approved", feed["rights"]["status"])
                self.assertTrue(
                    all(
                        feed["rights"][axis] == "allowed"
                        for axis in (
                            "commercial_use",
                            "result_redistribution",
                            "trajectory_redistribution",
                            "environment_terms",
                            "artifact_retention",
                            "derived_score_publication",
                        )
                    )
                )
                self.assertEqual(
                    feeds["aa-omniscience-benchmarkheaven-discovery"]["cadence"],
                    feed["cadence"],
                )
                self.assertTrue(feed["retention"]["store_artifact_bytes"])
                self.assertEqual("declared", feed["lineage"]["validation_status"])
                self.assertEqual("macroscopebench", family["correlated_family_group"])
                self.assertEqual(
                    "macroscopebench", feed["lineage"]["correlated_family_group"]
                )
        self.assertEqual(
            feeds["macroscopebench-medium-discovery"]["lineage"],
            feeds["macroscopebench-discovery"]["lineage"],
        )

    def test_instruction_following_ranks_on_the_aa_ifbench_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-instruction-following-model-configuration-direct-prompt-model-configuration-v1"
        # Artificial Analysis's single-turn IFBench through the same Benchmark Heaven
        # transport, rights, cadence and retention as AA-Omniscience.
        omniscience = feeds["aa-omniscience-benchmarkheaven-discovery"]
        feed = feeds["aa-ifbench-benchmarkheaven-discovery"]
        self.assertEqual("active", families["aa-ifbench"]["state"])
        self.assertEqual(["instruction-following"], families["aa-ifbench"]["candidate_cells"])
        self.assertEqual("instruction-following", groups[group_id]["cell_id"])
        self.assertEqual(
            {
                key: value
                for key, value in groups[
                    "rg-factuality-model-configuration-direct-prompt-model-configuration-v1"
                ].items()
                if key not in {"ranking_group_id", "cell_id"}
            },
            {
                key: value
                for key, value in groups[group_id].items()
                if key not in {"ranking_group_id", "cell_id"}
            },
        )
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "instruction-following" in row["candidate_cells"]
        }
        # LMArena's instruction-following arena (2026-11-01) keeps the cell live when
        # IFBench's roster trails the frontier; it ranks in its own arena group.
        self.assertEqual({"aa-ifbench", "lmarena-instruction-following"}, bound)
        self.assertEqual(
            ["instruction-following", "writing"],
            families["lmarena-instruction-following"]["candidate_cells"],
        )
        self.assertEqual("active", feed["state"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual("benchmarkheaven-api-json-v1", feed["adapter_id"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        for key in ("entity_kind", "interaction_policy", "configuration_passport_class"):
            self.assertEqual(omniscience[key], feed[key])
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(omniscience[key], feed[key])
        self.assertEqual(
            {
                "validation_status": "declared",
                "task_lineage_id": "aa-ifbench-tasks",
                "environment_lineage_id": "aa-ifbench-environments",
                "grader_lineage_id": "aa-ifbench-graders",
                "correlation_status": "unknown",
                "correlated_family_group": None,
            },
            feed["lineage"],
        )

    def test_content_safety_classification_ranks_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = (
            "rg-content-safety-classification-model-configuration-direct-prompt-"
            "model-configuration-v1"
        )
        feed = feeds["evalrank-content-safety-board-discovery"]
        self.assertEqual("active", families["evalrank-content-safety"]["state"])
        self.assertEqual("content-safety-classification", groups[group_id]["cell_id"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active"
            and "content-safety-classification" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-content-safety"}, bound)
        self.assertEqual("evalrank-content-safety-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # EvalRank's own Apache-2.0 results over CC-BY-4.0 and MIT item sets.
        self.assertEqual("approved", feed["rights"]["status"])
        self.assertEqual("Apache-2.0", feed["rights"]["harness_code_license"])
        self.assertEqual("CC-BY-4.0 AND MIT", feed["rights"]["task_data_license"])
        omniscience = feeds["aa-omniscience-benchmarkheaven-discovery"]
        for key in ("cadence", "retention"):
            self.assertEqual(omniscience[key], feed[key])
        self.assertEqual("declared", feed["lineage"]["validation_status"])
        self.assertEqual("evalrank-content-safety-tasks", feed["lineage"]["task_lineage_id"])

    def test_native_creation_and_design_preference_do_not_pool_evidence(self):
        feeds = manifest()["feeds"]

        def bound(cell):
            return [f for f in feeds if cell in f["candidate_cells"] and f["state"] == "active"]

        native = bound("coding-native")
        self.assertEqual(
            {"design-arena-android-discovery", "design-arena-react-native-discovery"},
            {f["feed_id"] for f in native},
        )
        for feed in native:
            self.assertEqual("intelligence-mobile-rsc-v1", feed["adapter_id"])
            self.assertEqual("design-arena-native", feed["lineage"]["correlated_family_group"])
            self.assertEqual(
                ["rg-coding-native-arena-system-crowd-pairwise-arena-system-v1"],
                feed["ranking_group_ids"],
            )

        judges = bound("design-taste")
        self.assertEqual(
            {"evalrank-design-taste-json-v1": "CC-BY-4.0", "evalrank-design-calista-json-v1": "MIT"},
            {r["adapter_id"]: r["rights"]["task_data_license"] for r in judges},
        )
        for judge in judges:
            self.assertEqual(
                ["rg-design-taste-model-configuration-direct-prompt-model-configuration-v1"],
                judge["ranking_group_ids"],
            )

    def test_multilingual_model_configurations_rank_on_evalranks_own_translation_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-multilingual-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-site-translation-board-discovery"]
        self.assertEqual("active", families["evalrank-site-translation"]["state"])
        self.assertEqual("multilingual", groups[group_id]["cell_id"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "multilingual" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-site-translation", "lmarena-non-english"}, bound)
        self.assertEqual("evalrank-site-translation-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # EvalRank's own Apache-2.0 results over its own strings and WMT24++ (both Apache-2.0).
        self.assertEqual("approved", feed["rights"]["status"])
        self.assertEqual("Apache-2.0", feed["rights"]["task_data_license"])
        safety = feeds["evalrank-content-safety-board-discovery"]
        for key in ("cadence", "retention"):
            self.assertEqual(safety[key], feed[key])
        self.assertEqual("evalrank-site-translation-tasks", feed["lineage"]["task_lineage_id"])

    def test_video_generation_model_configurations_rank_on_evalranks_own_clip_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-video-generation-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-stylised-clip-board-discovery"]
        self.assertEqual("active", families["evalrank-stylised-clip"]["state"])
        self.assertEqual("video-generation", groups[group_id]["cell_id"])
        self.assertEqual(
            groups["rg-multilingual-model-configuration-direct-prompt-model-configuration-v1"]["eligibility"],
            groups[group_id]["eligibility"],
        )
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "video-generation" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-stylised-clip", "lmarena-text-to-video", "lmarena-image-to-video"}, bound)
        self.assertEqual("evalrank-stylised-clip-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        self.assertEqual("approved", feed["rights"]["status"])
        self.assertEqual("Apache-2.0", feed["rights"]["task_data_license"])
        translation = feeds["evalrank-site-translation-board-discovery"]
        for key in ("cadence", "retention"):
            self.assertEqual(translation[key], feed[key])
        self.assertEqual("evalrank-stylised-clip-tasks", feed["lineage"]["task_lineage_id"])

    def test_reference_motion_splits_evalranks_own_board_from_the_video_edit_arena(self):
        payload = manifest()
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        own = "rg-reference-motion-model-configuration-direct-prompt-model-configuration-v1"
        arena = "rg-reference-motion-arena-system-crowd-pairwise-arena-system-v1"
        self.assertEqual({own, arena}, {key for key, row in groups.items() if row["cell_id"] == "reference-motion"})
        for group_id in (own, arena):
            twin = group_id.replace("reference-motion", "video-generation")
            self.assertEqual(groups[twin]["eligibility"], groups[group_id]["eligibility"])
        bound = {key: row["ranking_group_ids"] for key, row in feeds.items() if "reference-motion" in row["candidate_cells"]}
        self.assertEqual(
            {"evalrank-reference-motion-board-discovery": [own], "lmarena-video-edit-discovery": [arena]}, bound
        )
        feed = feeds["evalrank-reference-motion-board-discovery"]
        self.assertEqual("evalrank-reference-motion-board-json-v1", feed["adapter_id"])
        avatar = feeds["evalrank-talking-avatar-board-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(avatar[key], feed[key])
        self.assertEqual("evalrank-reference-motion-tasks", feed["lineage"]["task_lineage_id"])

    def test_talking_avatar_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-talking-avatar-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-talking-avatar-board-discovery"]
        self.assertEqual("active", families["evalrank-talking-avatar"]["state"])
        self.assertEqual("talking-avatar", groups[group_id]["cell_id"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "talking-avatar"],
        )
        # One family, like content-safety-classification: the shared eligibility's top-set and
        # single-winner floors (3 and 4 families) cannot be met, so it publishes explorer only.
        self.assertEqual(
            groups[
                "rg-content-safety-classification-model-configuration-direct-prompt-"
                "model-configuration-v1"
            ]["eligibility"],
            groups[group_id]["eligibility"],
        )
        self.assertLess(1, groups[group_id]["eligibility"]["top_set"]["minimum_families"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "talking-avatar" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-talking-avatar"}, bound)
        self.assertEqual("evalrank-talking-avatar-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        self.assertEqual("approved", feed["rights"]["status"])
        self.assertEqual("Apache-2.0", feed["rights"]["task_data_license"])
        clip = feeds["evalrank-stylised-clip-board-discovery"]
        for key in ("cadence", "retention"):
            self.assertEqual(clip[key], feed[key])
        self.assertEqual("evalrank-talking-avatar-tasks", feed["lineage"]["task_lineage_id"])

    def test_music_generation_ranks_only_on_music_arenas_instrumental_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-music-generation-arena-system-crowd-pairwise-arena-system-v1"
        feed = feeds["music-arena-instrumental-discovery"]
        family = families["music-arena-instrumental"]
        self.assertEqual("active", family["state"])
        self.assertEqual(["arena_system"], family["entity_kinds"])
        self.assertEqual(("declared", "music-arena-instrumental"), (family["correlation_status"], family["correlated_family_group"]))
        self.assertEqual("music-generation", groups[group_id]["cell_id"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "music-generation"],
        )
        # One family: the shared arena eligibility's top-set and single-winner floors
        # (3 and 4 families) cannot be met, so it publishes explorer only.
        self.assertEqual(
            groups["rg-video-generation-arena-system-crowd-pairwise-arena-system-v1"]["eligibility"],
            groups[group_id]["eligibility"],
        )
        self.assertLess(1, groups[group_id]["eligibility"]["top_set"]["minimum_families"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "music-generation" in row["candidate_cells"]
        }
        self.assertEqual({"music-arena-instrumental"}, bound)
        self.assertEqual("music-arena-instrumental-github-tsv-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        self.assertEqual(
            ("arena_system", "crowd_pairwise", "arena-system-v1"),
            (feed["entity_kind"], feed["interaction_policy"], feed["configuration_passport_class"]),
        )
        self.assertEqual("approved", feed["rights"]["status"])
        self.assertEqual("MIT", feed["rights"]["harness_code_license"])
        self.assertEqual("CC-BY-4.0", feed["rights"]["task_data_license"])
        # Monthly snapshots published with a lag: 60 d stale, 180 d stop recommending.
        self.assertEqual(
            ("validated", "periodic", 5_184_000, 15_552_000),
            (
                feed["cadence"]["status"],
                feed["cadence"]["mode"],
                feed["cadence"]["stale_after_seconds"],
                feed["cadence"]["stop_recommending_after_seconds"],
            ),
        )
        self.assertEqual("music-arena-instrumental-tasks", feed["lineage"]["task_lineage_id"])

    def test_speech_to_speech_ranks_on_the_three_artificial_analysis_speech_boards(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-speech-to-speech-model-configuration-direct-prompt-model-configuration-v1"
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "speech-to-speech"],
        )
        group = groups[group_id]
        # Explorer only: one publisher's runs of three benchmarks over the same rows.
        self.assertEqual("explorer", group["claim_ceiling"])
        self.assertIsNone(group["eligibility"]["top_set"])
        self.assertEqual(
            groups["rg-security-code-review-agent-system-agentic-agent-system-v1"]["eligibility"],
            group["eligibility"],
        )
        expected = {
            "artificialanalysis-big-bench-audio",
            "artificialanalysis-full-duplex-bench",
            "artificialanalysis-tau-voice",
        }
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "speech-to-speech" in row["candidate_cells"]
        }
        self.assertEqual(expected, bound)
        for family_id in sorted(expected):
            with self.subTest(family_id=family_id):
                family = families[family_id]
                feed = feeds[f"{family_id}-discovery"]
                self.assertEqual("active", family["state"])
                self.assertEqual(("unknown", None), (family["correlation_status"], family["correlated_family_group"]))
                self.assertEqual("artificialanalysis-speech-to-speech-flight-v1", feed["adapter_id"])
                self.assertEqual("higher", feed["metric_direction"])
                self.assertEqual([group_id], feed["ranking_group_ids"])
                self.assertEqual(
                    ("model_configuration", "direct_prompt", "model-configuration-v1"),
                    (feed["entity_kind"], feed["interaction_policy"], feed["configuration_passport_class"]),
                )
                self.assertEqual(feeds["cwe-bench-aa-discovery"]["rights"], feed["rights"])
                self.assertEqual(feeds["cwe-bench-aa-discovery"]["cadence"], feed["cadence"])
                self.assertEqual(f"{family_id}-tasks", feed["lineage"]["task_lineage_id"])

    def test_text_to_speech_ranks_on_the_artificial_analysis_speech_arena(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-text-to-speech-arena-system-crowd-pairwise-arena-system-v1"
        feed = feeds["artificialanalysis-speech-arena-discovery"]
        family = families["artificialanalysis-speech-arena"]
        self.assertEqual("active", family["state"])
        self.assertEqual(["text-to-speech"], family["candidate_cells"])
        self.assertEqual(["arena_system"], family["entity_kinds"])
        self.assertEqual("artificialanalysis-speech-arena", family["correlated_family_group"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "text-to-speech"],
        )
        self.assertEqual(
            groups["rg-image-generation-arena-system-crowd-pairwise-arena-system-v1"]["eligibility"],
            groups[group_id]["eligibility"],
        )
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "text-to-speech" in row["candidate_cells"]
        }
        self.assertEqual({"artificialanalysis-speech-arena"}, bound)
        self.assertEqual("artificialanalysis-speech-arena-flight-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual("arena_system", feed["entity_kind"])
        self.assertEqual("crowd_pairwise", feed["interaction_policy"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Same grant, same rights block as the Artificial Analysis cyber boards.
        self.assertEqual(feeds["cwe-bench-aa-discovery"]["rights"], feed["rights"])
        video = feeds["lmarena-text-to-video-discovery"]
        for key in ("cadence", "retention"):
            self.assertEqual(video[key], feed[key])
        self.assertEqual("artificialanalysis-speech-arena-tasks", feed["lineage"]["task_lineage_id"])

    def test_speech_to_text_ranks_only_on_artificial_analysis_aa_wer(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-speech-to-text-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["aa-speech-to-text-discovery"]
        self.assertEqual("active", families["aa-speech-to-text"]["state"])
        self.assertEqual("speech-to-text", groups[group_id]["cell_id"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "speech-to-text"],
        )
        # One family, like talking-avatar: the shared eligibility's top-set and single-winner
        # floors (3 and 4 families) cannot be met, so it publishes explorer only.
        self.assertEqual(
            groups[
                "rg-content-safety-classification-model-configuration-direct-prompt-"
                "model-configuration-v1"
            ]["eligibility"],
            groups[group_id]["eligibility"],
        )
        self.assertLess(1, groups[group_id]["eligibility"]["top_set"]["minimum_families"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "speech-to-text" in row["candidate_cells"]
        }
        self.assertEqual({"aa-speech-to-text"}, bound)
        self.assertEqual("artificialanalysis-speech-to-text-flight-v1", feed["adapter_id"])
        # AA-WER is an error rate: lower is better.
        self.assertEqual("lower", feed["metric_direction"])
        self.assertEqual("model_configuration", feed["entity_kind"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the AA cyber page feeds (same 2026-09-30 grant).
        cyber = feeds["deepsecbench-aa-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(cyber[key], feed[key])
        self.assertEqual("aa-speech-to-text-tasks", feed["lineage"]["task_lineage_id"])

    def test_image_edit_ranks_only_on_the_lmarena_image_edit_arena(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-image-edit-arena-system-crowd-pairwise-arena-system-v1"
        feed = feeds["lmarena-image-edit-discovery"]
        self.assertEqual("active", families["lmarena-image-edit"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "image-edit"],
        )
        # Same eligibility as the image-generation arena group it mirrors.
        self.assertEqual(
            groups["rg-image-generation-arena-system-crowd-pairwise-arena-system-v1"]["eligibility"],
            groups[group_id]["eligibility"],
        )
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "image-edit" in row["candidate_cells"]
        }
        self.assertEqual({"lmarena-image-edit"}, bound)
        self.assertEqual("lmarena-image-edit-hf-parquet-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the text-to-image feed (same CC-BY-4.0 dataset).
        t2i = feeds["lmarena-text-to-image-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(t2i[key], feed[key])
        # Separate battles from text-to-image: its own correlated-family group.
        self.assertEqual("lmarena-image-edit", feed["lineage"]["correlated_family_group"])

    def test_mesh_generation_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-mesh-generation-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-mesh-generation-board-discovery"]
        self.assertEqual("active", families["evalrank-mesh-generation"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "mesh-generation"],
        )
        # One family, like talking-avatar: explorer only.
        self.assertEqual(groups[
            "rg-talking-avatar-model-configuration-direct-prompt-model-configuration-v1"
        ]["eligibility"], groups[group_id]["eligibility"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "mesh-generation" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-mesh-generation"}, bound)
        self.assertEqual("evalrank-mesh-generation-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the other EvalRank-run board feeds.
        avatar = feeds["evalrank-talking-avatar-board-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(avatar[key], feed[key])
        self.assertEqual("evalrank-mesh-generation-tasks", feed["lineage"]["task_lineage_id"])

    def test_reranking_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        group_id = "rg-reranking-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-reranking-board-discovery"]
        self.assertEqual("active", families["evalrank-reranking"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "reranking"],
        )
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "reranking" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-reranking"}, bound)
        self.assertEqual("evalrank-reranking-board-json-v1", feed["adapter_id"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the web-search board's: both are EvalRank's own
        # Apache-2.0 data and results.
        web = feeds["evalrank-web-search-board-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(web[key], feed[key])
        # No MTEB cross-encoder feed is left: none scored a served reranker.
        self.assertFalse([f for f in feeds if f.startswith("mteb-") and f.endswith("-reranking-discovery")])

    def test_company_fit_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-company-fit-decision-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-company-fit-board-discovery"]
        self.assertEqual("active", families["evalrank-company-fit"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "company-fit-decision"],
        )
        # One family, like reranking: the same eligibility.
        self.assertEqual(groups[
            "rg-reranking-model-configuration-direct-prompt-model-configuration-v1"
        ]["eligibility"], groups[group_id]["eligibility"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "company-fit-decision" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-company-fit"}, bound)
        self.assertEqual("evalrank-company-fit-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # The items are private: only derived scores are published, so no task-data licence.
        self.assertIsNone(feed["rights"]["task_data_license"])
        self.assertEqual("allowed", feed["rights"]["derived_score_publication"])
        self.assertEqual(feeds["evalrank-reranking-board-discovery"]["retention"], feed["retention"])
        self.assertEqual("evalrank-company-fit-tasks", feed["lineage"]["task_lineage_id"])

    def test_quick_decision_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-quick-decision-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-quick-decision-board-discovery"]
        self.assertEqual("active", families["evalrank-quick-decision"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "quick-decision"],
        )
        # One family, like content-safety-classification: explorer only.
        self.assertEqual(groups[
            "rg-content-safety-classification-model-configuration-direct-prompt-model-configuration-v1"
        ]["eligibility"], groups[group_id]["eligibility"])
        bound = {row["benchmark_family_id"] for row in payload["feeds"] if "quick-decision" in row["candidate_cells"]}
        self.assertEqual({"evalrank-quick-decision"}, bound)
        self.assertEqual("evalrank-quick-decision-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the content-safety feed; the items are EvalRank's own.
        safety = feeds["evalrank-content-safety-board-discovery"]
        self.assertEqual({**safety["rights"], "task_data_license": "Apache-2.0"}, feed["rights"])
        for key in ("cadence", "retention"):
            self.assertEqual(safety[key], feed[key])
        self.assertEqual("evalrank-quick-decision-tasks", feed["lineage"]["task_lineage_id"])

    def test_sound_generation_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-sound-generation-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-sound-generation-board-discovery"]
        self.assertEqual("active", families["evalrank-sound-generation"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "sound-generation"],
        )
        # One family, like mesh-generation: explorer only.
        self.assertEqual(groups[
            "rg-mesh-generation-model-configuration-direct-prompt-model-configuration-v1"
        ]["eligibility"], groups[group_id]["eligibility"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "sound-generation" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-sound-generation"}, bound)
        self.assertEqual("evalrank-sound-generation-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the other EvalRank-run board feeds; the prompts
        # are EvalRank's own CC0-1.0 data.
        mesh = feeds["evalrank-mesh-generation-board-discovery"]
        self.assertEqual({**mesh["rights"], "task_data_license": "CC0-1.0"}, feed["rights"])
        for key in ("cadence", "retention"):
            self.assertEqual(mesh[key], feed[key])
        self.assertEqual("evalrank-sound-generation-tasks", feed["lineage"]["task_lineage_id"])

    def test_web_search_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-web-search-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-web-search-board-discovery"]
        self.assertEqual("active", families["evalrank-web-search"]["state"])
        self.assertEqual(
            [group_id],
            [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "web-search"],
        )
        # One family, like talking-avatar: explorer only.
        self.assertEqual(groups[
            "rg-content-safety-classification-model-configuration-direct-prompt-model-configuration-v1"
        ]["eligibility"], groups[group_id]["eligibility"])
        bound = {
            row["benchmark_family_id"]
            for row in payload["feeds"]
            if row["state"] == "active" and "web-search" in row["candidate_cells"]
        }
        self.assertEqual({"evalrank-web-search"}, bound)
        self.assertEqual("evalrank-web-search-board-json-v1", feed["adapter_id"])
        self.assertEqual("higher", feed["metric_direction"])
        self.assertEqual([group_id], feed["ranking_group_ids"])
        # Rights, cadence and retention copy the other EvalRank-run board feeds.
        avatar = feeds["evalrank-talking-avatar-board-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(avatar[key], feed[key])
        self.assertEqual("evalrank-web-search-tasks", feed["lineage"]["task_lineage_id"])

    def test_document_reading_ranks_only_on_evalranks_own_board(self):
        payload = manifest()
        feeds = {row["feed_id"]: row for row in payload["feeds"]}
        groups = {row["ranking_group_id"]: row for row in payload["ranking_groups"]}
        group_id = "rg-document-reading-model-configuration-direct-prompt-model-configuration-v1"
        feed = feeds["evalrank-document-reading-board-discovery"]
        self.assertEqual([group_id], [row["ranking_group_id"] for row in payload["ranking_groups"] if row["cell_id"] == "document-reading"])
        # One family, like web-search: explorer only.
        self.assertEqual(groups["rg-web-search-model-configuration-direct-prompt-model-configuration-v1"]["eligibility"], groups[group_id]["eligibility"])
        bound = {row["benchmark_family_id"] for row in payload["feeds"] if row["state"] == "active" and "document-reading" in row["candidate_cells"]}
        self.assertEqual({"evalrank-document-reading"}, bound)
        self.assertEqual(("evalrank-document-reading-board-json-v1", "higher", [group_id]), (feed["adapter_id"], feed["metric_direction"], feed["ranking_group_ids"]))
        avatar = feeds["evalrank-talking-avatar-board-discovery"]
        for key in ("rights", "cadence", "retention"):
            self.assertEqual(avatar[key], feed[key])

    def test_manifest_is_the_exact_public_taxonomy(self):
        payload = manifest()
        cells = payload["cells"]

        self.assertEqual(EXPECTED_CELL_IDS, tuple(row["cell_id"] for row in cells))
        self.assertNotIn("aliases", payload)
        # v2: cells are the published (active) public taxonomy.
        self.assertTrue(all(row["state"] == "active" for row in cells))
        self.assertTrue(all("rank_eligible_count" not in row for row in cells))
        self.assertTrue(all("eligibility" not in row for row in cells))
        self.assertNotIn("safety-robustness", EXPECTED_CELL_IDS)
        new_cells = {row["cell_id"]: row for row in cells[21:]}
        self.assertEqual(
            {
                "professional-deliverable-creation": {
                    "name": "Professional deliverables",
                    "definition": (
                        "Create review-ready professional work products from a complete "
                        "brief, domain context, and reference files."
                    ),
                    "entity_kinds": ["model", "agent"],
                },
                "computational-research-reproduction": {
                    "name": "Computational research reproduction",
                    "definition": (
                        "Reproduce published computational results by implementing or "
                        "executing experiments from papers, code, data, and environments."
                    ),
                    "entity_kinds": ["agent"],
                },
                "writing": {
                    "name": "Writing",
                    "definition": (
                        "Produce high-quality creative and long-form prose from an open "
                        "prompt, judged on human-preference writing quality."
                    ),
                    "entity_kinds": ["model", "agent"],
                },
                "security-code-review": {
                    "name": "Security code review",
                    "definition": (
                        "Find security vulnerabilities in real application code and fix "
                        "them without breaking legitimate behavior"
                    ),
                    "entity_kinds": ["agent"],
                },
                "code-review": {
                    "name": "Code review",
                    "definition": (
                        "Review a code change and catch the real bugs it introduces without "
                        "burying them in invalid or low-value comments"
                    ),
                    "entity_kinds": ["agent"],
                },
                "instruction-following": {
                    "name": "Instruction following",
                    "definition": (
                        "Follow every explicit instruction and output constraint in a prompt "
                        "exactly, and restate the stated requirements faithfully without "
                        "dropping or inventing any"
                    ),
                    "entity_kinds": ["model"],
                },
                "content-safety-classification": {
                    "name": "Content-safety classification",
                    "definition": (
                        "Classify text as safe or unsafe, flagging unsafe content with high "
                        "recall while rarely flagging harmless text that only sounds unsafe"
                    ),
                    "entity_kinds": ["model"],
                },
                "image-generation": {
                    "name": "Image generation",
                    "definition": "Generate images from a text prompt",
                    "entity_kinds": ["model"],
                },
                "video-generation": {
                    "name": "Video generation",
                    "definition": "Generate video from a text prompt or a still image",
                    "entity_kinds": ["model"],
                },
                "talking-avatar": {
                    "name": "Talking avatar",
                    "definition": "Lip-sync a still image to a recorded voice line",
                    "entity_kinds": ["model"],
                },
                "music-generation": {
                    "name": "Music generation",
                    "definition": "Generate instrumental music from a text prompt",
                    "entity_kinds": ["model"],
                },
                "speech-to-speech": {
                    "name": "Speech to speech",
                    "definition": "Hold a real-time spoken conversation, speech in and speech out",
                    "entity_kinds": ["model"],
                },
                "text-to-speech": {
                    "name": "Text to speech",
                    "definition": "Speak a line of text in a natural voice",
                    "entity_kinds": ["model"],
                },
                "speech-to-text": {
                    "name": "Speech to text",
                    "definition": "Transcribe speech in audio to text",
                    "entity_kinds": ["model"],
                },
                "web-search": {
                    "name": "Web search",
                    "definition": "Find the official web page for a query through a search API",
                    "entity_kinds": ["model"],
                },
                "image-edit": {
                    "name": "Image editing",
                    "definition": "Edit a given image to follow a text instruction",
                    "entity_kinds": ["model"],
                },
                "document-reading": {
                    "name": "Document reading",
                    "definition": "Transcribe a scanned or photographed document page to text",
                    "entity_kinds": ["model"],
                },
                "mesh-generation": {
                    "name": "3D model generation",
                    "definition": "Turn one product photo into a textured 3D model",
                    "entity_kinds": ["model"],
                },
                "reranking": {
                    "name": "Reranking",
                    "definition": "Order a knowledge base's search candidates by relevance to a question with a reranker",
                    "entity_kinds": ["model"],
                },
                "coding-native": {
                    "name": "Coding (native mobile)",
                    "definition": "Build native mobile interfaces from a specification",
                    "entity_kinds": ["model", "agent"],
                },
                "design-taste": {
                    "name": "Design taste",
                    "definition": "Predict human visual design preferences between two interfaces across both presentation orders",
                    "entity_kinds": ["model"],
                },
                "quick-decision": {
                    "name": "Quick decision",
                    "definition": (
                        "Make one short, typed choice about a text (what a mail is, what a reply means, "
                        "which record is meant, whether an act is allowed), and say so when the text leaves it open"
                    ),
                    "entity_kinds": ["model"],
                },
                "reference-motion": {
                    "name": "Reference motion",
                    "definition": (
                        "Make a video from photos of a subject that follows the action, timing and "
                        "camera path of a guide clip"
                    ),
                    "entity_kinds": ["model"],
                },
                "company-fit-decision": {
                    "name": "Company-fit decision",
                    "definition": (
                        "Judge from a company's home page whether it could buy what a seller sells, "
                        "scoring real later customers above the companies that did not buy"
                    ),
                    "entity_kinds": ["model"],
                },
                "sound-generation": {
                    "name": "Sound generation",
                    "definition": "Generate a short sound effect (UI, transition, impact, foley, ambience) from a text prompt at a target length",
                    "entity_kinds": ["model"],
                },
            },
            {
                cell_id: {
                    "name": row["name"],
                    "definition": row["definition"],
                    "entity_kinds": row["entity_kinds"],
                }
                for cell_id, row in new_cells.items()
            },
        )

    def test_every_cell_has_explicit_ordered_ranking_group_eligibility(self):
        payload = manifest()
        cell_ids = {cell["cell_id"] for cell in payload["cells"]}
        self.assertEqual(65, len(payload["ranking_groups"]))
        group_keys = set()
        covered_cells = set()

        for group in payload["ranking_groups"]:
            eligibility = group["eligibility"]
            key = tuple(group[dimension] for dimension in payload["ranking_group_dimensions"])
            with self.subTest(ranking_group_id=group["ranking_group_id"]):
                self.assertIn(group["cell_id"], cell_ids)
                self.assertNotIn(key, group_keys)
                group_keys.add(key)
                covered_cells.add(group["cell_id"])
                unresolved_dimensions = (
                    group["entity_kind"] == "unresolved",
                    group["interaction_policy"] == "unresolved",
                    group["configuration_passport_class"] == "unresolved-v1",
                )
                self.assertIn(sum(unresolved_dimensions), {0, 3})
                # v2: publication is decoupled from validation. An active
                # (published) group may report unvalidated calibration and a null
                # rank-eligible count; those fields no longer gate publication.
                if group["state"] == "quarantined":
                    self.assertIsNone(group["rank_eligible_count"])
                    self.assertTrue(group["quarantine_reason"])
                else:
                    self.assertIsNone(group["quarantine_reason"])
                self.assertGreaterEqual(eligibility["explorer"]["minimum_families"], 1)
                if any(unresolved_dimensions):
                    self.assertEqual("explorer", group["claim_ceiling"])
                if group["claim_ceiling"] == "explorer":
                    self.assertEqual("explorer", group["claim_ceiling"])
                    self.assertIsNone(eligibility["top_set"])
                    self.assertIsNone(eligibility["single_winner"])
                    self.assertIsNone(eligibility["superiority_threshold"])
                    self.assertIsNone(eligibility["practical_effect_floor"])
                    self.assertIsNone(eligibility["leave_one_family_out"])
                else:
                    self.assertEqual("single_winner", group["claim_ceiling"])
                    # v2: single-source rankings are allowed; the family floors
                    # may be as low as 1. The ordering invariant below still holds.
                    self.assertGreaterEqual(eligibility["top_set"]["minimum_families"], 1)
                    self.assertGreaterEqual(eligibility["single_winner"]["minimum_families"], 1)
                    self.assertGreaterEqual(
                        eligibility["single_winner"]["minimum_overlap"],
                        eligibility["top_set"]["minimum_overlap"],
                    )
                    self.assertIsNotNone(eligibility["superiority_threshold"])
                    self.assertIsNotNone(eligibility["practical_effect_floor"])
                    self.assertIsNotNone(eligibility["leave_one_family_out"])
                self.assertLess(0, eligibility["bootstrap_coverage_target"])
                self.assertLess(eligibility["bootstrap_coverage_target"], 1)
                self.assertEqual(10_000, eligibility["block_bootstrap"]["replicates"])
                self.assertEqual(
                    "uint64be(sha256(restricted_jcs({aggregation_input_digest,methodology_version}))[0:8])"
                    "&9007199254740991",
                    eligibility["block_bootstrap"]["seed_derivation"],
                )
                self.assertIn("native", eligibility["native_effect_policy"])
                self.assertIn("exclude", eligibility["missing_configuration_policy"])
                if eligibility["leave_one_family_out"] is not None:
                    self.assertTrue(eligibility["leave_one_family_out"]["required_for_single_winner"])

        self.assertEqual(cell_ids, covered_cells)

        new_groups = {
            group["cell_id"]: group
            for group in payload["ranking_groups"]
            if group["cell_id"] in set(EXPECTED_CELL_IDS[21:26])
        }
        # instruction-following, content-safety-classification (2026-10-21), image-generation
        # (2026-10-30), video-generation, talking-avatar, music-generation and speech-to-text
        # (2026-11-14) are checked below and by the general eligibility loop above.
        self.assertEqual(set(EXPECTED_CELL_IDS[21:26]), set(new_groups))
        groups_by_id = {group["ranking_group_id"]: group for group in payload["ranking_groups"]}
        self.assertEqual(
            groups_by_id["rg-image-generation-arena-system-crowd-pairwise-arena-system-v1"]["eligibility"],
            groups_by_id["rg-video-generation-arena-system-crowd-pairwise-arena-system-v1"]["eligibility"],
        )
        self.assertEqual(
            {
                "professional-deliverable-creation": (
                    "rg-professional-deliverable-creation-system-configuration-"
                    "system-system-configuration-v1"
                ),
                "computational-research-reproduction": (
                    "rg-computational-research-reproduction-agent-system-agentic-"
                    "agent-system-v1"
                ),
                "writing": (
                    "rg-writing-arena-system-crowd-pairwise-arena-system-v1"
                ),
                "security-code-review": (
                    "rg-security-code-review-agent-system-agentic-agent-system-v1"
                ),
                "code-review": (
                    "rg-code-review-agent-system-agentic-agent-system-v1"
                ),
            },
            {
                cell_id: group["ranking_group_id"]
                for cell_id, group in new_groups.items()
            },
        )
        self.assertEqual(
            ("arena_system", "crowd_pairwise", "arena-system-v1"),
            tuple(
                new_groups["writing"][key]
                for key in (
                    "entity_kind",
                    "interaction_policy",
                    "configuration_passport_class",
                )
            ),
        )
        self.assertEqual(
            ("system_configuration", "system", "system-configuration-v1"),
            tuple(
                new_groups["professional-deliverable-creation"][key]
                for key in (
                    "entity_kind",
                    "interaction_policy",
                    "configuration_passport_class",
                )
            ),
        )
        for cell_id in (
            "computational-research-reproduction",
            "security-code-review",
            "code-review",
        ):
            self.assertEqual(
                ("agent_system", "agentic", "agent-system-v1"),
                tuple(
                    new_groups[cell_id][key]
                    for key in (
                        "entity_kind",
                        "interaction_policy",
                        "configuration_passport_class",
                    )
                ),
            )
        # The writing cell publishes a single-winner arena-system group, while
        # the agent/system cells remain explorer-claim.
        self.assertEqual("single_winner", new_groups["writing"]["claim_ceiling"])
        self.assertTrue(
            all(
                new_groups[cell_id]["claim_ceiling"] == "explorer"
                for cell_id in (
                    "professional-deliverable-creation",
                    "computational-research-reproduction",
                    "security-code-review",
                    "code-review",
                )
            )
        )
        self.assertTrue(all(group["state"] == "active" for group in new_groups.values()))
        self.assertTrue(
            all(group["rank_eligible_count"] is None for group in new_groups.values())
        )
        self.assertTrue(
            all(
                group["eligibility"]["calibration_status"] == "unvalidated"
                for group in new_groups.values()
            )
        )

        # The writing cell carries a second, model-configuration group for
        # judge-scored direct-prompt boards (EQ-Bench Creative Writing v3); the
        # crowd-pairwise arena group above stays the cell's first published group.
        writing_model_group = next(
            group
            for group in payload["ranking_groups"]
            if group["ranking_group_id"]
            == "rg-writing-model-configuration-direct-prompt-model-configuration-v1"
        )
        self.assertEqual(
            ("writing", "model_configuration", "direct_prompt", "model-configuration-v1"),
            tuple(
                writing_model_group[key]
                for key in (
                    "cell_id",
                    "entity_kind",
                    "interaction_policy",
                    "configuration_passport_class",
                )
            ),
        )
        self.assertEqual("active", writing_model_group["state"])
        self.assertEqual(
            new_groups["writing"]["eligibility"], writing_model_group["eligibility"]
        )

        feed_states_by_group = {group["ranking_group_id"]: [] for group in payload["ranking_groups"]}
        for feed in payload["feeds"]:
            for group_id in feed["ranking_group_ids"]:
                feed_states_by_group[group_id].append(feed["state"])
        for group in payload["ranking_groups"]:
            feed_states = feed_states_by_group[group["ranking_group_id"]]
            if group["state"] == "quarantined":
                self.assertTrue(all(state == "quarantined" for state in feed_states))
            else:
                self.assertTrue(any(state != "quarantined" for state in feed_states))

    def test_discovery_inventory_does_not_claim_admission(self):
        families = manifest()["benchmark_families"]
        family_by_id = {row["benchmark_family_id"]: row for row in families}
        cell_ids = {row["cell_id"] for row in manifest()["cells"]}
        quarantined = {
            family_id
            for family_id, row in family_by_id.items()
            if row["state"] == "quarantined"
        }
        # v2: formerly-shadow families are now published (active). Publication
        # is decoupled from validation, so these carry their real (still
        # unvalidated / null-count) evidence while being active.
        active = {
            family_id
            for family_id, row in family_by_id.items()
            if row["state"] == "active"
        }

        self.assertEqual(
            {
                "aider-polyglot",
                "bfcl-v4",
                "swe-bench-live",
                "swe-bench-verified",
                "swe-bench-pro",
                "steel-current-composites",
                # Rosters trail the live frontier (newest scored model > 45 days, 2026-09-27).
                "agents-last-exam",
                "frontiermath-v2",
                "tau2-bench",
                "tau-voice",
                "terminal-bench-2-1",
                "theagentcompany",
                "video-mme",
                # Replaced by lmarena-instruction-following (2026-09-28 audit).
                "lmarena-creative-writing",
            },
            quarantined,
        )
        self.assertEqual(
            {
                "arc-agi-2",
                "deepswe",
                "hle",
                "livebench-agentic-coding",
                "livebench-reasoning",
                "livecodebench",
                "mcp-atlas",
                "scicode",
                "simpleqa-verified",
                "terminal-bench-4-0",
                "webdev-arena",
                "mteb-beir",
                "mteb-eng-v2",
                "mteb-longembed",
                "mteb-followir",
                "mteb-rar-b",
                "mteb-multilingual-v2",
                # 2026-09-28 audit: new and activated scheduler-refreshable feeds.
                "lmarena-instruction-following",
                "eqbench-creative-writing-v3",
                "frontiercode",
                "swe-rebench",
                "toolathlon",
                "tau3-banking-knowledge",
                "facts-grounding-v2",
                "vectara-hhem",
                # 2026-09-29: AA-Omniscience via the Benchmark Heaven API.
                "aa-omniscience",
                # 2026-09-30: the security-code-review cell's two ranking families.
                "deepsecbench-aa",
                "cwe-bench-aa",
                # 2026-10-04: the code-review cell's one ranking family.
                "macroscopebench-medium",
                # 2026-10-18: Zapier's first-party AutomationBench board, the tool-orchestration
                # family that still scores new releases after its three peers stopped.
                "automationbench",
                # 2026-10-21: the instruction-following cell's one family (AA IFBench).
                "aa-ifbench",
                # 2026-10-21: the content-safety-classification cell's one family, EvalRank's
                # own open board (no public board scored general LLMs as classifiers).
                "evalrank-content-safety",
                # 2026-10-29: LMArena non-English, vision, and text-factuality arenas.
                "lmarena-non-english",
                "lmarena-vision",
                "lmarena-text-factuality",
                # 2026-10-30: the image-generation cell's family, LMArena text-to-image.
                "lmarena-text-to-image",
                # 2026-11-14: the video-generation cell's families, LMArena t2v and i2v.
                "lmarena-text-to-video",
                "lmarena-image-to-video",
                # 2026-11-14: EvalRank's own stylised-clip board (video-generation).
                "evalrank-stylised-clip",
                # 2026-11-14: the talking-avatar cell's one family, EvalRank's own board.
                "evalrank-talking-avatar",
                # 2026-11-14: the music-generation cell's one family, Music Arena instrumental.
                "music-arena-instrumental",
                # 2026-11-14: the speech-to-speech cell's three families, Artificial Analysis.
                "artificialanalysis-big-bench-audio",
                "artificialanalysis-full-duplex-bench",
                "artificialanalysis-tau-voice",
                # 2026-11-14: the text-to-speech cell's family, the Artificial Analysis
                # Speech Arena (AA's 2026-09-30 fetch-and-republish grant).
                "artificialanalysis-speech-arena",
                # 2026-11-14: the speech-to-text cell's one family, Artificial Analysis AA-WER.
                "aa-speech-to-text",
                # 2026-11-14: the web-search cell's one family, EvalRank's own web-search board.
                "evalrank-web-search",
                # 2026-12-06: the document-reading cell's one family, EvalRank's own board.
                "evalrank-document-reading",
                # 2026-10-29: the multilingual model-configuration group's family, EvalRank's
                # own open site-translation board (covers ar/he/hi/th, reasoning off).
                "evalrank-site-translation",
                # 2026-10-31: the Artificial Analysis cost-per-task board, a cost family that
                # binds no cell and supplies measured per-effort cost multipliers.
                "aa-intelligence-index-cost-per-task",
                # 2026-12-06: the image-edit cell's one family, LMArena image edit.
                "lmarena-image-edit",
                # 2026-12-06: the mesh-generation cell's one family, EvalRank's own board.
                "evalrank-mesh-generation",
                # 2026-12-07: the sound-generation cell's one family, EvalRank's own board.
                "evalrank-sound-generation",
                # 2026-12-09: the reranking cell's one family, EvalRank's own board.
                "evalrank-reranking",
                # 2026-12-14: the company-fit-decision cell's one family, EvalRank's own board.
                "evalrank-company-fit",
                "design-arena-android",
                "design-arena-react-native",
                "evalrank-design-taste",
                "evalrank-design-calista",
                # 2026-12-27: the quick-decision cell's one family, EvalRank's own board.
                "evalrank-quick-decision",
                # 2026-12-31: the reference-motion cell: EvalRank's own board and LMArena's video edit.
                "evalrank-reference-motion",
                "lmarena-video-edit",
            },
            active,
        )
        self.assertEqual(144, len(families))
        self.assertEqual(EXPECTED_FAMILY_IDS, tuple(row["benchmark_family_id"] for row in families))
        self.assertTrue(all(row["rank_eligible_count"] is None for row in families))
        self.assertTrue(all(set(row["candidate_cells"]) <= cell_ids for row in families))
        self.assertTrue(all("saturated" not in row for row in families))
        self.assertTrue(
            all(
                bool(row["quarantine_reason"]) == (row["state"] == "quarantined")
                for row in families
            )
        )
        # Parsed and ingested but deliberately non-ranking: exploit-PoC work is not code
        # review, a refusal rate is a veto input, never a quality score, and the
        # every-effort MacroscopeBench board would rank each model at its best effort.
        shadow = {
            family_id
            for family_id, row in family_by_id.items()
            if row["state"] == "shadow"
        }
        self.assertEqual(
            {"cybergym-e2e-aa", "deepsecbench-aa-refusal", "macroscopebench", "ugi-refusal"},
            shadow,
        )
        self.assertTrue(all(
            row["state"] == "discovered"
            for row in families
            if row["benchmark_family_id"] not in quarantined | active | shadow
        ))

        declared_correlations = {
            row["benchmark_family_id"]: row["correlated_family_group"]
            for row in families
            if row["correlation_status"] == "declared"
        }
        self.assertEqual(
            {
                "tau2-bench": "tau2",
                "tau-voice": "tau2",
                "hle-with-tools": "hle",
                "hle": "hle",
                "crmarena-pro-service": "crmarena-pro",
                "crmarena-pro": "crmarena-pro",
                "healthbench": "healthbench",
                "healthbench-professional": "healthbench",
                "core-bench-reproducibility": "core-bench",
                "aider-polyglot": "aider-polyglot",
                "itbench": "k8s-live-incident",
                "aiopslab": "k8s-live-incident",
                "sregym": "k8s-live-incident",
                "swe-bench-live": "github-issue-resolution",
                "swe-rebench": "github-issue-resolution",
                "mmlu-pro": "mmlu-lineage",
                "mmlu-prox": "mmlu-lineage",
                "global-mmlu": "mmlu-lineage",
                "browsecomp-plus": "browsecomp",
                "browsecomp": "browsecomp",
                "terminal-bench-2-1": "terminal-bench-2-1",
                "terminal-bench-4-0": "terminal-bench-2-1",
                "scicode": "scicode",
                "arc-agi-2": "arc-agi-2",
                "frontiermath-v2": "frontiermath",
                "simpleqa-verified": "simpleqa",
                "theagentcompany": "theagentcompany",
                "video-mme": "video-mme",
                "webdev-arena": "webdev-arena",
                "design-arena-android": "design-arena-native",
                "design-arena-react-native": "design-arena-native",
                "mteb-beir": "mteb-beir",
                "mteb-eng-v2": "mteb-eng-v2",
                "mteb-longembed": "mteb-longembed",
                "mteb-followir": "mteb-followir",
                "mteb-rar-b": "mteb-rar-b",
                "mteb-multilingual-v2": "mteb-multilingual-v2",
                "lmarena-creative-writing": "lmarena-creative-writing",
                "mcp-atlas": "mcp-atlas",
                "lmarena-instruction-following": "lmarena-creative-writing",
                "tau3-banking-knowledge": "tau2",
                # One board read twice: the medium-effort rows are a subset of the
                # every-effort table, so the two families are never independent evidence.
                "macroscopebench-medium": "macroscopebench",
                "macroscopebench": "macroscopebench",
                # non_english tags battles from the text arena's one vote pool.
                "lmarena-non-english": "lmarena-creative-writing",
                "lmarena-vision": "lmarena-vision",
                "lmarena-text-to-image": "lmarena-text-to-image",
                "lmarena-image-edit": "lmarena-image-edit",
                "lmarena-text-to-video": "lmarena-text-to-video",
                "lmarena-image-to-video": "lmarena-image-to-video",
                "lmarena-video-edit": "lmarena-video-edit",
                "lmarena-text-factuality": "lmarena-text-factuality",
                # Music Arena's votes are their own pool, separate from every LMArena arena.
                "music-arena-instrumental": "music-arena-instrumental",
                "artificialanalysis-speech-arena": "artificialanalysis-speech-arena",
            },
            declared_correlations,
        )
        feeds = manifest()["feeds"]
        self.assertEqual(151, len(feeds))
        self.assertEqual(EXPECTED_FEED_IDS, tuple(row["feed_id"] for row in feeds))

    def test_itbench_is_not_executable_without_exact_configuration_identity(self):
        payload = manifest()
        family = next(
            row for row in payload["benchmark_families"] if row["benchmark_family_id"] == "itbench"
        )
        feed = next(row for row in payload["feeds"] if row["feed_id"] == "itbench-discovery")

        self.assertEqual("discovered", family["state"])
        self.assertEqual("quarantined", feed["state"])
        self.assertIn("exact evaluated configuration identity", feed["quarantine_reason"])

    def test_bfcl_v4_is_quarantined_as_a_non_updating_source(self):
        payload = manifest()
        family = next(
            row for row in payload["benchmark_families"] if row["benchmark_family_id"] == "bfcl-v4"
        )
        feed = next(row for row in payload["feeds"] if row["feed_id"] == "bfcl-v4-discovery")

        self.assertEqual("quarantined", family["state"])
        self.assertEqual("quarantined", feed["state"])
        self.assertIn("non-updating source", feed["quarantine_reason"])

    def test_aider_polyglot_is_quarantined_as_a_stale_roster_source(self):
        payload = manifest()
        family = next(
            row for row in payload["benchmark_families"] if row["benchmark_family_id"] == "aider-polyglot"
        )
        feed = next(row for row in payload["feeds"] if row["feed_id"] == "aider-polyglot-discovery")

        self.assertEqual("quarantined", family["state"])
        self.assertEqual("quarantined", feed["state"])
        self.assertIn("stale relative to the live model landscape", feed["quarantine_reason"])

    def test_swe_bench_live_is_quarantined_as_a_lagging_source(self):
        payload = manifest()
        family = next(
            row for row in payload["benchmark_families"] if row["benchmark_family_id"] == "swe-bench-live"
        )
        feed = next(row for row in payload["feeds"] if row["feed_id"] == "swe-bench-live-discovery")

        self.assertEqual("quarantined", family["state"])
        self.assertEqual("quarantined", feed["state"])
        self.assertIn("trails the live model landscape", feed["quarantine_reason"])

    def test_user_value_research_wave_maps_to_existing_decision_groups(self):
        payload = manifest()
        family_by_id = {
            row["benchmark_family_id"]: row for row in payload["benchmark_families"]
        }
        _RESEARCH_WAVE_FAMILIES = frozenset({
            "mcp-atlas",
            "browsecomp",
            "toolathlon",
            "agents-last-exam",
            "automationbench",
            "officeqa-pro",
            "finance-agent-v2",
            "deepswe",
        })
        # A family may now carry additional aggregator feeds alongside its
        # discovery feed; this wave assertion is about the discovery feed.
        feed_by_family = {
            row["benchmark_family_id"]: row for row in payload["feeds"]
            if row["benchmark_family_id"] in _RESEARCH_WAVE_FAMILIES
            and row["feed_id"].endswith("-discovery")
        }
        mcp = ("mcp-tool-orchestration", "rg-mcp-tool-orchestration-agent-system-agentic-agent-system-v1")
        crm = ("enterprise-crm-workflow", "rg-enterprise-crm-workflow-agent-system-agentic-agent-system-v1")
        expected = {
            "mcp-atlas": (mcp,),
            "browsecomp": (("web-browsing", "rg-web-browsing-agent-system-agentic-agent-system-v1"),),
            "toolathlon": (mcp,),
            "agents-last-exam": (("professional-deliverable-creation", "rg-professional-deliverable-creation-system-configuration-system-system-configuration-v1"),),
            # Multi-app business workflows are both enterprise workflow and MCP-style tool
            # orchestration (2026-10-18), so AutomationBench is a candidate for both cells.
            "automationbench": (crm, mcp),
            "officeqa-pro": (("rag-retrieval", "rg-rag-retrieval-system-configuration-system-system-configuration-v1"),),
            "finance-agent-v2": (("finance", "rg-finance-agent-system-agentic-agent-system-v1"),),
            "deepswe": (("coding-general", "rg-coding-general-agent-system-agentic-agent-system-v1"),),
        }

        self.assertEqual(set(expected), set(feed_by_family))

        # The one wave family that also carries a search-configuration feed is
        # asserted directly, since the discovery filter above excludes it.
        browsecomp_search = next(
            row for row in payload["feeds"]
            if row["feed_id"] == "browsecomp-openrouter-search"
        )
        self.assertEqual("system_configuration", browsecomp_search["entity_kind"])
        self.assertEqual(
            ["rg-web-browsing-system-configuration-system-system-configuration-v1"],
            browsecomp_search["ranking_group_ids"],
        )

        for family_id, bindings in expected.items():
            with self.subTest(family_id=family_id):
                family = family_by_id[family_id]
                feed = feed_by_family[family_id]
                cell_ids = [cell_id for cell_id, _ in bindings]
                self.assertEqual(cell_ids, family["candidate_cells"])
                self.assertEqual(cell_ids, feed["candidate_cells"])
                self.assertEqual([group_id for _, group_id in bindings], feed["ranking_group_ids"])
                if family_id not in {
                    "agents-last-exam",
                    "automationbench",
                    "deepswe",
                    "mcp-atlas",
                    "toolathlon",
                }:
                    self.assertEqual("discovered", family["state"])
                    self.assertEqual("discovered", feed["state"])
                    self.assertIsNone(feed["adapter_id"])
                    self.assertEqual("approved", feed["rights"]["status"])
                    self.assertEqual("unvalidated", feed["cadence"]["status"])
                    self.assertFalse(feed["retention"]["store_artifact_bytes"])

    def test_replayable_user_value_feeds_are_refreshable_but_not_rank_eligible(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["benchmark_family_id"]: row for row in payload["feeds"]}
        expected = {
            "agents-last-exam": ("agents-last-exam-official-json-v1", "CC-BY-4.0"),
            "deepswe": ("deepswe-v1-1-official-json-v1", "Apache-2.0"),
        }

        for family_id, (adapter_id, data_license) in expected.items():
            with self.subTest(family_id=family_id):
                family = families[family_id]
                feed = feeds[family_id]
                # agents-last-exam is quarantined as stale (roster trails the frontier).
                expected_state = "quarantined" if family_id == "agents-last-exam" else "active"
                self.assertEqual(expected_state, family["state"])
                self.assertEqual(expected_state, feed["state"])
                self.assertEqual(adapter_id, feed["adapter_id"])
                self.assertEqual("higher", feed["metric_direction"])
                self.assertIsNone(feed["rank_eligible_count"])
                self.assertEqual("approved", feed["rights"]["status"])
                self.assertEqual(data_license, feed["rights"]["task_data_license"])
                self.assertEqual("allowed", feed["rights"]["result_redistribution"])
                self.assertEqual("allowed", feed["rights"]["artifact_retention"])
                self.assertEqual("allowed", feed["rights"]["environment_terms"])
                self.assertTrue(feed["retention"]["store_artifact_bytes"])
                self.assertEqual(
                    {
                        "status": "validated",
                        "mode": "periodic",
                        "stale_after_seconds": 172_800,
                        "stop_recommending_after_seconds": 604_800,
                        "as_of": None,
                        "upstream_version": None,
                    },
                    feed["cadence"],
                )
                self.assertEqual("validated", feed["lineage"]["validation_status"])
                self.assertEqual("unknown", feed["lineage"]["correlation_status"])
                self.assertIsNone(feed["lineage"]["correlated_family_group"])

    def test_tau2_feeds_are_quarantined_as_stale(self):
        payload = manifest()
        families = {row["benchmark_family_id"]: row for row in payload["benchmark_families"]}
        feeds = {row["benchmark_family_id"]: row for row in payload["feeds"]}
        expected = {
            "tau2-bench": "tau2-bench-submissions-json-v1",
            "tau-voice": "tau-voice-submissions-json-v1",
        }

        for family_id, adapter_id in expected.items():
            with self.subTest(family_id=family_id):
                family = families[family_id]
                feed = feeds[family_id]
                # Roster trails the live frontier (2026-09-27): withdrawn, evidence kept.
                self.assertEqual("quarantined", family["state"])
                self.assertEqual("quarantined", feed["state"])
                self.assertIn("trails the live model landscape", feed["quarantine_reason"])
                self.assertEqual(adapter_id, feed["adapter_id"])
                self.assertEqual("higher", feed["metric_direction"])
                self.assertIsNone(feed["rank_eligible_count"])
                self.assertEqual("approved", feed["rights"]["status"])
                self.assertEqual("MIT", feed["rights"]["task_data_license"])
                self.assertEqual(
                    "not-applicable-repo-data-view", feed["rights"]["harness_code_license"]
                )
                self.assertTrue(feed["retention"]["store_artifact_bytes"])
                self.assertEqual(
                    {
                        "status": "validated",
                        "mode": "periodic",
                        "stale_after_seconds": 2_592_000,
                        "stop_recommending_after_seconds": 15_552_000,
                        "as_of": None,
                        "upstream_version": None,
                    },
                    feed["cadence"],
                )
                self.assertEqual("declared", feed["lineage"]["correlation_status"])
                self.assertEqual("tau2", feed["lineage"]["correlated_family_group"])

    def test_github_issue_swe_families_share_one_uncalibrated_lineage(self):
        payload = manifest()
        family_ids = {"swe-bench-live", "swe-rebench"}
        families = [
            family
            for family in payload["benchmark_families"]
            if family["benchmark_family_id"] in family_ids
        ]
        feeds = [
            feed
            for feed in payload["feeds"]
            if feed["benchmark_family_id"] in family_ids
        ]

        self.assertEqual(
            family_ids,
            {family["benchmark_family_id"] for family in families},
        )
        self.assertEqual(
            {("declared", "github-issue-resolution")},
            {
                (family["correlation_status"], family["correlated_family_group"])
                for family in families
            },
        )
        self.assertEqual(
            {("declared", "github-issue-resolution")},
            {
                (
                    feed["lineage"]["correlation_status"],
                    feed["lineage"]["correlated_family_group"],
                )
                for feed in feeds
            },
        )

    def test_new_research_jobs_are_exact_preview_hypotheses(self):
        payload = manifest()
        family_by_id = {
            row["benchmark_family_id"]: row for row in payload["benchmark_families"]
        }
        expected = {
            "gdpval": (
                "GDPval",
                "professional-deliverable-creation",
                "system_configuration",
                {
                    "cross-occupation-mixture",
                    "one-shot-complete-context",
                    "tooling-scaffold-sensitive",
                    "human-pairwise-primary",
                    "automated-grader-not-independent",
                },
            ),
            "paperbench": (
                "PaperBench",
                "computational-research-reproduction",
                "agent_system",
                {
                    "ml-paper-only",
                    "from-scratch-implementation",
                    "judge-model-dependent",
                    "third-party-assets",
                    "high-cost",
                },
            ),
            "core-bench-reproducibility": (
                "CORE-Bench (computational reproducibility)",
                "computational-research-reproduction",
                "agent_system",
                {
                    "measured-top-cohort-compression",
                    "active-validity-revision",
                    "scaffold-sensitive",
                    "multidimensional-utility",
                },
            ),
        }

        for family_id, (display_name, cell_id, entity_kind, flags) in expected.items():
            with self.subTest(family_id=family_id):
                family = family_by_id[family_id]
                self.assertEqual(display_name, family["display_name"])
                self.assertEqual([cell_id], family["candidate_cells"])
                self.assertEqual([entity_kind], family["entity_kinds"])
                self.assertEqual("discovered", family["state"])
                self.assertIsNone(family["rank_eligible_count"])
                self.assertEqual(flags, set(family["research_flags"]))

        self.assertFalse(
            any(
                "judge" in family_id or "rewardbench" in family_id
                for family_id in family_by_id
            )
        )

        feeds = {
            row["feed_id"]: row
            for row in payload["feeds"]
            if row["benchmark_family_id"] in expected
        }
        self.assertEqual(
            {
                "gdpval-discovery",
                "paperbench-full-discovery",
                "core-bench-v1-1-mainline-discovery",
                "core-bench-v1-1-ood-discovery",
            },
            set(feeds),
        )
        for feed in feeds.values():
            with self.subTest(feed_id=feed["feed_id"]):
                family = family_by_id[feed["benchmark_family_id"]]
                self.assertEqual(family["candidate_cells"], feed["candidate_cells"])
                self.assertEqual("discovered", feed["state"])
                self.assertIsNone(feed["adapter_id"])
                self.assertIsNone(feed["rank_eligible_count"])
                self.assertEqual("approved", feed["rights"]["status"])
                self.assertEqual("unvalidated", feed["cadence"]["status"])
                self.assertEqual("unknown", feed["lineage"]["validation_status"])
                self.assertFalse(feed["retention"]["store_artifact_bytes"])

        core_feeds = [
            row
            for row in feeds.values()
            if row["benchmark_family_id"] == "core-bench-reproducibility"
        ]
        self.assertEqual(2, len(core_feeds))
        self.assertEqual(
            {("declared", "core-bench")},
            {
                (
                    feed["lineage"]["correlation_status"],
                    feed["lineage"]["correlated_family_group"],
                )
                for feed in core_feeds
            },
        )
        self.assertEqual(
            {tuple(feed["ranking_group_ids"]) for feed in core_feeds},
            {
                (
                    "rg-computational-research-reproduction-agent-system-"
                    "agentic-agent-system-v1",
                )
            },
        )

    def test_feeds_have_complete_rights_cadence_retention_and_lineage(self):
        payload = manifest()
        family_by_id = {
            row["benchmark_family_id"]: row for row in payload["benchmark_families"]
        }
        feed_family_ids = set()
        rights_keys = {
            "status",
            "harness_code_license",
            "task_data_license",
            "commercial_use",
            "result_redistribution",
            "trajectory_redistribution",
            "environment_terms",
            "artifact_retention",
            "derived_score_publication",
        }

        for feed in payload["feeds"]:
            with self.subTest(feed_id=feed["feed_id"]):
                family = family_by_id[feed["benchmark_family_id"]]
                feed_family_ids.add(feed["benchmark_family_id"])
                self.assertEqual(family["candidate_cells"], feed["candidate_cells"])
                self.assertIsNone(feed["rank_eligible_count"])
                # Only a cost feed binds no cell and no ranking group.
                self.assertEqual(
                    not feed["candidate_cells"], feed["feed_id"] in COST_FEED_IDS
                )
                self.assertEqual(bool(feed["candidate_cells"]), bool(feed["ranking_group_ids"]))
                if feed["state"] == "discovered":
                    self.assertIsNone(feed["adapter_id"])
                    self.assertIsNone(feed["metric_direction"])
                if feed["state"] in {"active", "shadow"}:
                    self.assertIn(feed["metric_direction"], {"higher", "lower"})
                self.assertEqual(rights_keys, set(feed["rights"]))
                self.assertIn(feed["rights"]["status"], {"approved", "blocked", "unknown"})
                self.assertIn(feed["cadence"]["status"], {"unvalidated", "validated"})
                if feed["cadence"]["status"] == "unvalidated":
                    self.assertTrue(
                        all(feed["cadence"][key] is None for key in (
                            "mode", "stale_after_seconds",
                            "stop_recommending_after_seconds", "as_of", "upstream_version",
                        ))
                    )
                elif feed["cadence"]["mode"] == "frozen":
                    self.assertIsNotNone(feed["cadence"]["as_of"])
                    self.assertIsNotNone(feed["cadence"]["upstream_version"])
                self.assertIsInstance(feed["retention"]["store_artifact_bytes"], bool)
                if feed["rights"]["artifact_retention"] == "unknown":
                    self.assertFalse(feed["retention"]["store_artifact_bytes"])
                self.assertIsNone(feed["retention"]["maximum_days"])
                if feed["lineage"]["validation_status"] == "unknown":
                    self.assertIsNone(feed["lineage"]["task_lineage_id"])
                    self.assertIsNone(feed["lineage"]["environment_lineage_id"])
                    self.assertIsNone(feed["lineage"]["grader_lineage_id"])
                else:
                    self.assertTrue(feed["lineage"]["task_lineage_id"])
                    self.assertTrue(feed["lineage"]["environment_lineage_id"])
                    self.assertTrue(feed["lineage"]["grader_lineage_id"])
                self.assertEqual(
                    family["correlated_family_group"],
                    feed["lineage"]["correlated_family_group"],
                )
                if family["correlation_status"] == "unknown":
                    self.assertIsNone(family["correlated_family_group"])

        self.assertEqual(set(family_by_id), feed_family_ids)
        recovered_directions = {
            feed["feed_id"]: feed["metric_direction"]
            for feed in payload["feeds"]
            if feed["metric_direction"] is not None
        }
        self.assertEqual(
            {
                "agents-last-exam-discovery": "higher",
                "arc-agi-2-discovery": "higher",
                "bfcl-v4-discovery": "higher",
                "deepswe-discovery": "higher",
                "aider-polyglot-discovery": "higher",
                "frontiermath-v2-discovery": "higher",
                "hle-discovery": "higher",
                "itbench-discovery": "higher",
                "livebench-agentic-coding-discovery": "higher",
                "livebench-reasoning-discovery": "higher",
                "livecodebench-discovery": "higher",
                "mcp-atlas-discovery": "higher",
                "scicode-discovery": "higher",
                "simpleqa-verified-discovery": "higher",
                "swe-bench-live-discovery": "higher",
                "tau2-bench-discovery": "higher",
                "tau-voice-discovery": "higher",
                "terminal-bench-2-1-discovery": "higher",
                "terminal-bench-4-0-discovery": "higher",
                "theagentcompany-discovery": "higher",
                "video-mme-discovery": "higher",
                "webdev-arena-discovery": "higher",
                "mteb-beir-embedding-discovery": "higher",
                "mteb-eng-v2-embedding-discovery": "higher",
                "mteb-longembed-embedding-discovery": "higher",
                "mteb-followir-embedding-discovery": "higher",
                "mteb-rar-b-embedding-discovery": "higher",
                "mteb-multilingual-v2-embedding-discovery": "higher",
                "lmarena-creative-writing-discovery": "higher",
                "lmarena-instruction-following-discovery": "higher",
                "eqbench-creative-writing-v3-discovery": "higher",
                "terminal-bench-4-0-vals-discovery": "higher",
                "frontiercode-discovery": "higher",
                "swe-rebench-discovery": "higher",
                "toolathlon-discovery": "higher",
                "tau3-banking-knowledge-discovery": "higher",
                "facts-grounding-v2-discovery": "higher",
                "vectara-hhem-discovery": "higher",
                "aa-omniscience-benchmarkheaven-discovery": "higher",
                "deepsecbench-aa-discovery": "higher",
                "cwe-bench-aa-discovery": "higher",
                "cybergym-e2e-aa-discovery": "higher",
                # Lower-is-better feeds: a refusal rate (shadow, never ranked) and the
                # cost-per-task board (a cost feed that binds no cell).
                "deepsecbench-aa-refusal-discovery": "lower",
                "macroscopebench-medium-discovery": "higher",
                "macroscopebench-discovery": "higher",
                "automationbench-discovery": "higher",
                "aa-ifbench-benchmarkheaven-discovery": "higher",
                "evalrank-content-safety-board-discovery": "higher",
                "lmarena-non-english-discovery": "higher",
                "lmarena-vision-discovery": "higher",
                "lmarena-text-to-image-discovery": "higher",
                "lmarena-text-to-video-discovery": "higher",
                "lmarena-image-to-video-discovery": "higher",
                "evalrank-stylised-clip-board-discovery": "higher",
                "evalrank-talking-avatar-board-discovery": "higher",
                "music-arena-instrumental-discovery": "higher",
                "artificialanalysis-big-bench-audio-discovery": "higher",
                "artificialanalysis-full-duplex-bench-discovery": "higher",
                "artificialanalysis-tau-voice-discovery": "higher",
                "artificialanalysis-speech-arena-discovery": "higher",
                "aa-speech-to-text-discovery": "lower",
                "evalrank-web-search-board-discovery": "higher",
                "evalrank-document-reading-board-discovery": "higher",
                "lmarena-text-factuality-discovery": "higher",
                "evalrank-site-translation-board-discovery": "higher",
                "aa-intelligence-index-cost-per-task-benchmarkheaven-discovery": "lower",
                # A refusal rate on unrestricted creative writing (shadow, a filter input).
                "ugi-refusal-discovery": "lower",
                "lmarena-image-edit-discovery": "higher",
                "evalrank-mesh-generation-board-discovery": "higher",
                "evalrank-sound-generation-board-discovery": "higher",
                "evalrank-reranking-board-discovery": "higher",
                "evalrank-company-fit-board-discovery": "higher",
                "design-arena-android-discovery": "higher",
                "design-arena-react-native-discovery": "higher",
                "evalrank-design-taste-discovery": "higher",
                "evalrank-design-calista-discovery": "higher",
                "evalrank-quick-decision-board-discovery": "higher",
                "evalrank-reference-motion-board-discovery": "higher",
                "lmarena-video-edit-discovery": "higher",
            },
            recovered_directions,
        )
        feed_counts = Counter(feed["benchmark_family_id"] for feed in payload["feeds"])
        self.assertEqual(2, feed_counts.pop("core-bench-reproducibility"))
        self.assertEqual(2, feed_counts.pop("itbench"))
        # Each MTEB family exposes one embedder feed.
        for mteb_family in _MTEB_FAMILY_IDS:
            self.assertEqual(1, feed_counts.pop(mteb_family))
        # Families whose scores are also published by an aggregator carry that
        # aggregator's feed alongside their own discovery feed.
        for aggregated_family, expected_feeds in _AGGREGATED_FAMILY_FEEDS.items():
            self.assertEqual(len(expected_feeds), feed_counts.pop(aggregated_family))
        for replaced_family, expected_feeds in _REPLACED_SOURCE_FAMILY_FEEDS.items():
            self.assertEqual(len(expected_feeds), feed_counts.pop(replaced_family))
        self.assertTrue(all(count == 1 for count in feed_counts.values()))

        self.assertEqual([], manifest_semantic_errors(payload))

    def test_cross_record_semantic_guard_rejects_broken_links(self):
        mutations = {
            "unknown group cell": lambda payload: payload["ranking_groups"][0].update(
                cell_id="missing-cell"
            ),
            "unknown family cell": lambda payload: payload["benchmark_families"][0][
                "candidate_cells"
            ].append("missing-cell"),
            "unknown feed family": lambda payload: payload["feeds"][0].update(
                benchmark_family_id="missing-family"
            ),
            "feed-family candidate mismatch": lambda payload: payload["feeds"][0][
                "candidate_cells"
            ].append("factuality"),
            # feeds[0] is active; drop it to discovered so its family's derived
            # aggregate state no longer matches the declared active family state.
            "feed-family state mismatch": lambda payload: payload["feeds"][0].update(
                state="discovered", adapter_id=None, metric_direction=None
            ),
            "implemented feed without metric direction": lambda payload: payload[
                "feeds"
            ][0].update(metric_direction=None),
            # v2: rank-eligible counts are allowed on active feeds; the retained
            # rule is that a NON-active feed may not claim them.
            "non-active feed with rank-eligible observations": lambda payload: next(
                feed for feed in payload["feeds"] if feed["state"] == "discovered"
            ).update(rank_eligible_count=1),
            "feed-family entity mismatch": lambda payload: payload["feeds"][0].update(
                entity_kind="unresolved"
            ),
            "feed-group identity mismatch": lambda payload: payload["feeds"][0].update(
                ranking_group_ids=[payload["ranking_groups"][-1]["ranking_group_id"]]
            ),
            "feed-family correlation mismatch": lambda payload: payload["feeds"][0][
                "lineage"
            ].update(
                correlation_status="declared",
                correlated_family_group="wrong-family",
            ),
            # v2: the retained active-cell invariant is that an active
            # (published) cell must still be covered by an active ranking group.
            # Quarantine the sole group of an active cell to violate it.
            "active cell without active group": lambda payload: next(
                group
                for group in payload["ranking_groups"]
                if group["cell_id"] == "reasoning"
            ).update(state="quarantined"),
            "cost feed with a ranking group": lambda payload: next(
                feed for feed in payload["feeds"] if not feed["candidate_cells"]
            ).update(
                ranking_group_ids=[payload["ranking_groups"][0]["ranking_group_id"]]
            ),
            "cost feed that is higher-is-better": lambda payload: next(
                feed for feed in payload["feeds"] if not feed["candidate_cells"]
            ).update(metric_direction="higher"),
            "group-cell public entity mismatch": lambda payload: next(
                cell
                for cell in payload["cells"]
                if cell["cell_id"] == "function-calling"
            ).update(entity_kinds=["model", "tool"]),
        }

        for name, mutate in mutations.items():
            with self.subTest(name=name):
                candidate = manifest()
                mutate(candidate)
                self.assertTrue(manifest_semantic_errors(candidate))

    def test_multi_feed_family_lifecycle_is_derived_without_lockstep(self):
        payload = manifest()
        family = next(
            row
            for row in payload["benchmark_families"]
            if row["benchmark_family_id"] == "core-bench-reproducibility"
        )
        feeds = [
            row
            for row in payload["feeds"]
            if row["benchmark_family_id"] == family["benchmark_family_id"]
        ]
        self.assertEqual(2, len(feeds))

        feeds[0]["state"] = "shadow"
        feeds[0]["adapter_id"] = "core-mainline-v1"
        feeds[0]["metric_direction"] = "higher"
        family["state"] = "shadow"
        self.assertEqual([], manifest_semantic_errors(payload))

        feeds[1]["state"] = "quarantined"
        feeds[1]["quarantine_reason"] = "OOD feed is not yet replayable."
        self.assertIsNone(family["quarantine_reason"])
        self.assertEqual([], manifest_semantic_errors(payload))

    def test_active_group_publication_is_decoupled_from_independent_validation(self):
        # v2: publication (state) is decoupled from validation. An active
        # (published) ranking group with unvalidated calibration, a null
        # rank-eligible count, and no independent validated families is coherent
        # — the removed rules no longer withhold it. The live manifest already
        # publishes such a group, so it must carry no semantic errors.
        group_id = (
            "rg-coding-general-model-configuration-direct-prompt-"
            "model-configuration-v1"
        )
        baseline = manifest()
        group = next(
            row
            for row in baseline["ranking_groups"]
            if row["ranking_group_id"] == group_id
        )
        self.assertEqual("active", group["state"])
        self.assertEqual("unvalidated", group["eligibility"]["calibration_status"])
        self.assertIsNone(group["rank_eligible_count"])
        self.assertEqual([], manifest_semantic_errors(baseline))

        # The one active-group invariant kept under v2: an active group whose
        # cell is not itself active is still incoherent and must error.
        broken = manifest()
        next(
            cell for cell in broken["cells"] if cell["cell_id"] == "coding-general"
        )["state"] = "preview"
        state_errors = manifest_semantic_errors(broken)
        self.assertTrue(
            any(
                "active ranking group" in error and "cell is not active" in error
                for error in state_errors
            ),
            state_errors,
        )

    def test_manifest_matches_its_closed_public_schema_surface(self):
        payload = manifest()
        schema = load_json(REPO_ROOT / "schemas" / "evalrank-manifest.schema.json")

        self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(payload), set(schema["properties"]))
        self.assertEqual(set(payload), set(schema["required"]))
        self.assertEqual("1", schema["properties"]["schema_version"]["const"])

        for rows_key, definition_name in (
            ("cells", "Cell"),
            ("ranking_groups", "RankingGroup"),
            ("benchmark_families", "BenchmarkFamily"),
            ("feeds", "Feed"),
        ):
            definition = schema["$defs"][definition_name]
            self.assertFalse(definition["additionalProperties"])
            for row in payload[rows_key]:
                with self.subTest(rows_key=rows_key, row=row):
                    self.assertEqual(set(row), set(definition["properties"]))
                    self.assertEqual(set(row), set(definition["required"]))

        for feed in payload["feeds"]:
            for key, definition_name in (
                ("rights", "Rights"),
                ("cadence", "Cadence"),
                ("retention", "Retention"),
                ("lineage", "Lineage"),
            ):
                definition = schema["$defs"][definition_name]
                self.assertEqual(set(feed[key]), set(definition["properties"]))
                self.assertEqual(set(feed[key]), set(definition["required"]))

    def test_core_fixture_is_an_exact_manifest_projection(self):
        fixture_rows = sample_use_case_catalog().to_dict()["use_cases"]
        manifest_rows = manifest()["cells"]
        expected_rows = [
            {
                "object": "use_case",
                "id": row["cell_id"],
                "name": row["name"],
                "definition": row["definition"],
                "entity_kinds": row["entity_kinds"],
                "rank_policy": "ranked",
                "is_overlay": False,
            }
            for row in manifest_rows
        ]

        self.assertEqual(expected_rows, fixture_rows)


if __name__ == "__main__":
    unittest.main()
