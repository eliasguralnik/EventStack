from ..api import ApiRouter, Dispatcher
from ..lifecycle import LifecycleManager
from ..transports.websocket import WebSocketServer
from .container import Container


def register_modules(
    root: type,
    container: Container,
    *, websocket: bool = False, on_controller=None, on_instance=None,
) -> None:

    visited: set[type] = set()
    controllers: list[type] = []
    providers: dict[type, None] = {}

    api_router = ApiRouter()
    container.register_instance(ApiRouter, api_router)
    container.register_provider(Dispatcher)
    container.register_provider(WebSocketServer)
    lifecycle = LifecycleManager()
    container.register_instance(LifecycleManager, lifecycle)
    if websocket:
        lifecycle.register(container.resolve(WebSocketServer))

    def visit(module: type) -> None:

        if module in visited:
            return

        visited.add(module)

        for imported in module.__module_imports__:
            visit(imported)

        for provider in module.__module_providers__:
            container.register_provider(provider)
            providers[provider] = None

        for controller in module.__module_controllers__:
            container.register_provider(controller)
            controllers.append(controller)

        if module.__module_subscribers__:
            broker = container.resolve(module.__module_broker__)
            for router in module.__module_subscribers__:
                broker.include_router(router)

    visit(root)
    container.validate_overrides()

    for provider in providers:
        instance = container.resolve(provider)
        if on_instance is not None:
            on_instance(instance)
        lifecycle.register(instance)

    for controller in controllers:
        instance = container.resolve(controller)
        if on_instance is not None:
            on_instance(instance)
        api_router.register_controller(instance)
        if on_controller is not None:
            on_controller(instance)
