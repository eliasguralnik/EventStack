from typing import Annotated, TypeVar

from faststream import Context, Depends

from .container import Container


T = TypeVar("T")


def Inject(token: type[T]) -> T:

    async def resolve(
        container: Annotated[Container, Context("container")],
    ) -> T:
        return container.resolve(token)

    return Depends(resolve)