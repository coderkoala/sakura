"""Composition root wiring the bounded Sakura subsystems."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .abroad import abroad_capabilities
from .approvals import ApprovalStore
from .asks import ask_capabilities
from .audit import AuditLog
from .brief import brief_capabilities
from .browser import BrowserAccess, browser_capabilities
from .builtins import default_registry
from .calendar import CalendarStore, calendar_capabilities
from .capabilities import Capability, CapabilityContext, CapabilityRegistry
from .captures import CaptureStore, capture_capabilities
from .clearing import clearing_capabilities
from .commitments import CommitmentStore, commitment_capabilities
from .config import Config, load_config
from .contacts import ContactStore, contact_capabilities
from .conversations import ConversationStore
from .data import DataManager
from .db import Database
from .documents import DocumentIndex
from .doing import doing_capabilities
from .drafts import DraftStore, draft_capabilities
from .executor import Executor
from .faces import faces_capabilities
from .feeds import feed_capabilities
from .focus import focus_capabilities
from .goals import GoalStore, goal_capabilities
from .history import history_capabilities
from .jobs import JobManager
from .journeys import journey_capabilities
from .ledger import ledger_capabilities
from .library import Library
from .library import load as load_library
from .limits import apply as apply_limits
from .local_commands import LocalConfig, load_local, local_capabilities
from .containers import container_capabilities
from .machine import machine_capabilities
from .mail import MailStore, mail_capabilities
from .manifest import ManifestLoad, load_manifest
from .manifest_bridge import ManifestBridge, build_manifest_bridge
from .mcp import McpAccess, load_mcp, mcp_capabilities
from .memory import MemoryStore
from .model_packages import ModelPackages
from .models import ModelRegistry
from .money import money_capabilities
from .music import music_capabilities
from .nepal import nepal_capabilities
from .editing import editing_capabilities
from .opening import opening_capabilities
from .pages import page_capabilities
from .planner import Planner
from .plans import plan_capability
from .policy import Policy
from .post import post_capabilities
from .privacy_status import privacy_capabilities
from .records import RecordStore, record_capabilities
from .reference import Reference, reference_capabilities
from .remote import RemoteConfig, load_remote, remote_capabilities
from .renewals import RenewalStore, renewal_capabilities
from .repos import repo_capabilities
from .routines import RoutineConfig, load_routines, routine_capabilities
from .rules import RuleConfig, load_rules, sleeps_until, tick
from .runtime import RuntimePaths
from .screen import ScreenAccess, screen_capabilities
from .selfhealth import health_capabilities
from .service import ModelServiceManager
from .session import SessionManager
from .shelf import Shelf, find_capability
from .shelving import shelving_capabilities
from .spending import spending_capabilities
from .tasks import TaskManager
from .tidy import pdf_capabilities, tidy_capabilities
from .tryout import tryout_capability
from .tryout import usable as can_try
from .undo import UndoStore, undo_capabilities
from .upkeep import upkeep_capabilities
from .voice import VoiceStore, voice_capabilities
from .waiting import WaitingStore, waiting_capabilities
from .watchers import WatcherStore, watcher_capabilities
from .web import WebAccess, web_capabilities
from .wellbeing import WellbeingStore, wellbeing_capabilities
from .windows import window_capabilities


@dataclass
class SakuraApp:
    paths: RuntimePaths
    config: Config
    db: Database
    registry: CapabilityRegistry
    policy: Policy
    approvals: ApprovalStore
    audit: AuditLog
    memory: MemoryStore
    contacts: ContactStore
    drafts: DraftStore
    calendar: CalendarStore
    waiting: WaitingStore
    commitments: CommitmentStore
    renewals: RenewalStore
    mail: MailStore
    captures: CaptureStore
    watchers: WatcherStore
    goals: GoalStore
    wellbeing: WellbeingStore
    records: RecordStore
    voice: VoiceStore
    conversations: ConversationStore
    data: DataManager
    executor: Executor
    models: ModelRegistry
    model_packages: ModelPackages
    model_service: ModelServiceManager
    planner: Planner
    jobs: JobManager
    tasks: TaskManager
    documents: DocumentIndex
    sessions: SessionManager
    remote: RemoteConfig
    mcp: McpAccess
    library: Library
    web: WebAccess
    browser: BrowserAccess
    screen: ScreenAccess
    undo: UndoStore
    local: LocalConfig
    routines: RoutineConfig
    rules: RuleConfig
    reference: Reference
    config_file: Path

    @classmethod
    def create(
        cls,
        *,
        paths: RuntimePaths | None = None,
        config: Config | None = None,
        config_path: Path | str | None = None,
        session_name: str | None = None,
        library: Library | None = None,
    ) -> "SakuraApp":
        paths = paths or RuntimePaths.from_env()
        if config is None:
            named = config_path is not None
            config = load_config(config_path if named else paths.config_file, missing_ok=not named)
        paths.ensure_dirs()
        db = Database(paths.db_path)
        sessions = SessionManager(db, override_name=session_name)
        registry = default_registry()
        remote = load_remote(paths.remote_path)
        for capability in remote_capabilities(remote):
            registry.register(capability)
        library = library or load_library()
        mcp = McpAccess(load_mcp(paths.mcp_path), paths.data_dir / "mcp-tools.json")
        on_shelf = [*library.capabilities, *mcp_capabilities(mcp)]
        for capability in on_shelf:
            registry.register(capability)
        web = WebAccess(config)
        browser = BrowserAccess(config, paths.data_dir / "browser", paths.repo_root / "browser")
        screen = ScreenAccess(config)
        policy = Policy(web)
        approvals = ApprovalStore(db)
        audit = AuditLog(db)
        undo = UndoStore(db)
        memory = MemoryStore(db, default_ttl_days=config.memory_default_ttl_days)
        contacts = ContactStore(db)
        drafts = DraftStore(db)
        calendar = CalendarStore(paths.calendar_path)
        waiting = WaitingStore(db)
        commitments = CommitmentStore(db)
        renewals = RenewalStore(db)
        mail = MailStore(db)
        captures = CaptureStore(db)
        watchers = WatcherStore(db)
        goals = GoalStore(db)
        wellbeing = WellbeingStore(db)
        records = RecordStore(db)
        voice = VoiceStore(db)
        conversations = ConversationStore(db)
        documents = DocumentIndex(db, config)
        data = DataManager(
            db,
            paths,
            memory,
            conversations,
            audit,
            contacts=contacts,
            drafts=drafts,
            waiting=waiting,
            commitments=commitments,
            renewals=renewals,
            mail=mail,
            captures=captures,
            watchers=watchers,
            goals=goals,
            wellbeing=wellbeing,
            records=records,
            voice=voice,
            conversation_retention_days=config.conversation_retention_days,
        )
        executor = Executor(
            registry,
            policy,
            approvals,
            audit,
            approval_ttl_seconds=config.approval_ttl_seconds,
            memory_store=memory,
            document_store=documents,
            contact_store=contacts,
            draft_store=drafts,
            calendar_store=calendar,
            waiting_store=waiting,
            commitment_store=commitments,
            renewal_store=renewals,
            mail_store=mail,
            capture_store=captures,
            watcher_store=watchers,
            goal_store=goals,
            wellbeing_store=wellbeing,
            record_store=records,
            voice_store=voice,
            session_manager=sessions,
            undo_store=undo,
        )
        models = ModelRegistry(config)
        model_packages = ModelPackages(config, db)
        model_service = ModelServiceManager(
            config, models, paths.systemd_user_dir, package_manager=model_packages, prompts_dir=paths.data_dir / "prompt-cache"
        )
        jobs = JobManager(
            db,
            executor,
            systemd_dir=paths.systemd_user_dir,
            default_timeout_s=config.job_default_timeout_s,
            repo_root=paths.repo_root,
            session_manager=sessions,
        )
        tasks = TaskManager(db, executor, session_manager=sessions)
        registry.register(plan_capability(registry, tasks))
        local = load_local(paths.local_path)
        local_caps = list(local_capabilities(local))
        for capability in local_caps:
            registry.register(capability)
        apply_limits(paths.config_dir / "never.txt")
        rules = load_rules(paths.rules_path)
        reference = Reference(paths.data_dir / "reference.db")
        for capability in [*reference_capabilities(reference), *([tryout_capability()] if can_try() else [])]:
            registry.register(capability)
        jobs.asleep = lambda: sleeps_until(app.rules, datetime.now(UTC)) is not None
        routines = load_routines(paths.routines_path)
        routine_caps = routine_capabilities(routines, registry, tasks)
        for capability in routine_caps:
            registry.register(capability)
        shelf_caps = [
            *on_shelf,
            *([registry.get("shell.run")] if registry.has("shell.run") else []),
            *contact_capabilities(),
            *draft_capabilities(),
            *calendar_capabilities(),
            *waiting_capabilities(),
            *commitment_capabilities(),
            *renewal_capabilities(),
            *mail_capabilities(),
            *capture_capabilities(),
            *health_capabilities(),
            *nepal_capabilities(),
            *watcher_capabilities(),
            *goal_capabilities(),
            *ledger_capabilities(),
            *wellbeing_capabilities(),
            *record_capabilities(),
            *focus_capabilities(),
            *history_capabilities(),
            *money_capabilities(),
            *repo_capabilities(),
            *post_capabilities(),
            *machine_capabilities(), *container_capabilities(),
            *clearing_capabilities(),
            *shelving_capabilities(),
            *abroad_capabilities(),
            *faces_capabilities(),
            *upkeep_capabilities(),
            *feed_capabilities(),
            *page_capabilities(),
            *journey_capabilities(),
            *ask_capabilities(),
            *doing_capabilities(),
            *opening_capabilities(), *editing_capabilities(),
            *music_capabilities(),
            *privacy_capabilities(),
            *voice_capabilities(),
            *window_capabilities(),
            *brief_capabilities(),
            *spending_capabilities(),
            *tidy_capabilities(),
            *pdf_capabilities(),
            *undo_capabilities(),
            *local_caps,
            *routine_caps,
        ]
        # A tool that is registered for the shelf and forgotten in the list above was never offered to the model.
        listed = {capability.id for capability in shelf_caps}
        shelf_caps += [each for each in registry.list() if each.on_shelf and each.id not in listed and not each.id.startswith("numbers.")]  # calc.run does those
        shelf = Shelf(shelf_caps, {name: server.about for name, server in mcp.config.servers.items()})
        registry.register(find_capability(shelf))
        planner = Planner(
            config=config,
            models=models,
            registry=registry,
            executor=executor,
            conversations=conversations,
            db=db,
            session_manager=sessions,
            package_manager=model_packages,
            memory=memory,
            shelf=shelf,
            web=web,
            browser=browser,
            model_service=model_service,
            documents=documents,
            reference=reference,
        )
        app = cls(
            paths=paths,
            config=config,
            db=db,
            registry=registry,
            policy=policy,
            approvals=approvals,
            audit=audit,
            memory=memory,
            contacts=contacts,
            drafts=drafts,
            calendar=calendar,
            waiting=waiting,
            commitments=commitments,
            renewals=renewals,
            mail=mail,
            captures=captures,
            watchers=watchers,
            goals=goals,
            wellbeing=wellbeing,
            records=records,
            voice=voice,
            conversations=conversations,
            data=data,
            executor=executor,
            models=models,
            model_packages=model_packages,
            model_service=model_service,
            planner=planner,
            jobs=jobs,
            tasks=tasks,
            documents=documents,
            sessions=sessions,
            remote=remote,
            mcp=mcp,
            library=library,
            web=web,
            browser=browser,
            screen=screen,
            undo=undo,
            local=local,
            routines=routines,
            rules=rules,
            reference=reference,
            config_file=Path(config_path).expanduser() if config_path is not None else paths.config_file,
        )
        executor.app = app
        jobs.each_minute = lambda: tick(app)
        app.set_web(config.web_mode)
        app.set_browser(config.browser_mode)
        app.set_screen(config.screen_mode)
        return app

    def _offer(self, capabilities: list[Capability], enabled: bool) -> None:
        for capability in capabilities:
            if self.registry.has(capability.id) and not enabled:
                self.registry.remove(capability.id)
            elif enabled and not self.registry.has(capability.id):
                self.registry.register(capability)

    def set_web(self, mode: str) -> None:
        """Let this running Sakura look things up, or not. While it may not, the tools for it do not exist."""
        self.web.mode = mode
        self._offer(web_capabilities(self.web), self.web.enabled)

    def set_browser(self, mode: str) -> None:
        """The same for the browser window. Its tools do not exist either while something that it needs is missing."""
        self.browser.mode = mode
        self._offer(browser_capabilities(self.browser), self.browser.usable())

    def set_screen(self, mode: str) -> None:
        """Screen reading with OCR exists only when turned on and a display/Spectacle/tesseract are there."""
        self.screen.mode = mode
        self._offer(screen_capabilities(self.screen), self.screen.usable())

    def context(self) -> CapabilityContext:
        return CapabilityContext(
            cwd=str(Path.cwd()),
            memory=self.memory,
            documents=self.documents,
            contacts=self.contacts,
            drafts=self.drafts,
            calendar=self.calendar,
            waiting=self.waiting,
            commitments=self.commitments,
            renewals=self.renewals,
            mail=self.mail,
            captures=self.captures,
            watchers=self.watchers,
            goals=self.goals,
            wellbeing=self.wellbeing,
            records=self.records,
            voice=self.voice,
        )

    def manifest(self, max_age_days: int = 30) -> ManifestLoad:
        return load_manifest(self.paths.manifest_path, max_age_days=max_age_days)

    def manifest_bridge(self, max_age_days: int = 30) -> ManifestBridge:
        return build_manifest_bridge(self.manifest(max_age_days=max_age_days))

    def close(self) -> None:
        self.mcp.close()
        self.db.close()
