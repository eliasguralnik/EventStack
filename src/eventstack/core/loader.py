from ..api.dispatcher import Dispatcher
from ..api.router import ApiRouter
from ..health import HealthRegistry
from ..lifecycle import LifecycleManager
from ..logger import Logger
from .container import Container
from .provider import Provider, Scope


def _token_of(entry: type | Provider) -> type:
    return entry.token if isinstance(entry, Provider) else entry


def register_modules(
    root: type,
    container: Container,
    *,
    on_controller=None,
    on_scoped_controller=None,
    on_instance=None,
) -> None:
    visited: set[type] = set()
    controllers: list[type] = []
    providers: dict[type, None] = {}
    module_members: list[tuple[type, list[type]]] = []
    exported_by_module: dict[type, set[type]] = {}
    imported_by_module: dict[type, set[type]] = {}
    encapsulated_owner: dict[type, type] = {}
    private_tokens: dict[type, type] = {}
    global_exports: set[type] = set()

    container.register_instance(Container, container)
    container.register_contextual(
        Logger,
        lambda consumer: Logger(consumer.__name__ if consumer is not None else "EventStack"),
    )
    api_router = ApiRouter()
    container.register_instance(ApiRouter, api_router)
    container.register_provider(Dispatcher)
    lifecycle = LifecycleManager()
    container.register_instance(LifecycleManager, lifecycle)
    health = HealthRegistry(lifecycle)
    container.register_instance(HealthRegistry, health)

    module_logger = Logger("ModuleLoader")

    def visit(module: type) -> None:
        if not isinstance(module, type) or not hasattr(module, "__module_imports__"):
            name = getattr(module, "__name__", repr(module))
            raise ValueError(f"{name} is missing @Module")

        if module in visited:
            return

        visited.add(module)

        imported_public: set[type] = set()
        for imported in module.__module_imports__:
            visit(imported)
            imported_public.update(exported_by_module.get(imported, ()))

        imported_by_module[module] = imported_public

        own_tokens: list[type] = []
        for provider in module.__module_providers__:
            container.register_provider(provider)
            token = _token_of(provider)
            providers[token] = None
            own_tokens.append(token)

        controller_tokens: list[type] = []
        for controller in module.__module_controllers__:
            container.register_provider(controller)
            controllers.append(controller)
            controller_tokens.append(controller)

        module_members.append((module, [*own_tokens, *controller_tokens]))

        is_global = getattr(module, "__module_global__", False) is True
        raw_exports = getattr(module, "__module_exports__", None)
        if raw_exports is None:
            exported_tokens = set(own_tokens) | imported_public
            exported_by_module[module] = exported_tokens
            if is_global:
                global_exports.update(exported_tokens)
        else:
            available = set(own_tokens) | imported_public
            exported_tokens = set()
            for entry in raw_exports:
                token = _token_of(entry)
                if token not in available:
                    raise ValueError(
                        f"{module.__name__} exports {token.__name__}, "
                        f"which is not provided or imported by {module.__name__}"
                    )
                exported_tokens.add(token)
            exported_by_module[module] = exported_tokens
            if is_global:
                global_exports.update(exported_tokens)
            for token in own_tokens:
                encapsulated_owner[token] = module
                if token not in exported_tokens:
                    private_tokens[token] = module

        module_logger.debug(f"{module.__name__} initialized")

    visit(root)
    container.validate_overrides()

    for module, members in module_members:
        visible_imports = imported_by_module.get(module, set())
        for member in members:
            for dep in container.dependencies_of(member):
                private_owner = private_tokens.get(dep)
                if private_owner is not None and private_owner is not module:
                    raise ValueError(
                        f"{member.__name__} (in {module.__name__}) cannot inject private provider "
                        f"{dep.__name__} from {private_owner.__name__}. "
                        f"Export it in {private_owner.__name__} to share it."
                    )
                owner = encapsulated_owner.get(dep)
                if (
                    owner is not None
                    and owner is not module
                    and dep not in visible_imports
                    and dep not in global_exports
                ):
                    raise ValueError(
                        f"{member.__name__} (in {module.__name__}) cannot inject {dep.__name__} "
                        f"from {owner.__name__}. Import {owner.__name__} in {module.__name__} "
                        f"or mark {owner.__name__} with global_=True."
                    )

    for provider in providers:
        if container.effective_scope(provider) is not Scope.SINGLETON:
            continue
        instance = container.resolve(provider)
        if on_instance is not None:
            on_instance(instance)
        lifecycle.register(instance)
        health.register(instance)

    for controller in controllers:
        if container.effective_scope(controller) is Scope.REQUEST:
            api_router.register_scoped_controller(
                controller,
                container,
                on_instance=on_instance,
            )
            if on_scoped_controller is not None:
                on_scoped_controller(controller)
            continue
        instance = container.resolve(controller)
        if on_instance is not None:
            on_instance(instance)
        api_router.register_controller(instance)
        health.register(instance)
        if on_controller is not None:
            on_controller(instance)
