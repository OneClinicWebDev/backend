from rest_framework.pagination import PageNumberPagination


class PaginaOpcional(PageNumberPagination):
    page_size = 25
    page_size_query_param = "tamanho"
    max_page_size = 100

    def paginate_queryset(self, queryset, request, view=None):
        if "page" not in request.query_params and "tamanho" not in request.query_params:
            return None
        if hasattr(queryset, "ordered") and not queryset.ordered:
            queryset = queryset.order_by("pk")
        return super().paginate_queryset(queryset, request, view)
