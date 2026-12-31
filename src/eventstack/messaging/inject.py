from typing import Annotated, TypeVar

from ..core.container import Container


T = TypeVar("T")


def Inject(token: type[T]) -> T:

    try:
        from faststream import Context, Depends
    except ImportError as exc:
        raise RuntimeError("Inject requires a broker integration, e.g. eventstack add mqtt") from exc

    async def resolve(
        container: Annotated[Container, Context("container")],
    ) -> T:
        return container.resolve(token)

    return Depends(resolve)
