import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

class SearchableChoices extends StatefulWidget {
  const SearchableChoices({
    super.key,
    required this.label,
    required this.options,
    required this.selected,
    required this.onSelect,
    this.multiple = false,
    this.errorText,
  });

  final String label;
  final Map<String, String> options;
  final Set<String> selected;
  final ValueChanged<String>? onSelect;
  final bool multiple;
  final String? errorText;

  @override
  State<SearchableChoices> createState() => _SearchableChoicesState();
}

class _SearchableChoicesState extends State<SearchableChoices> {
  final _anchorFocus = FocusNode();
  final _menu = MenuController();

  @override
  void dispose() {
    _anchorFocus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final value = widget.multiple
        ? widget.selected.isEmpty
              ? '全部'
              : '已选 ${widget.selected.length} 项'
        : widget.selected.isEmpty
        ? null
        : widget.options[widget.selected.single];
    final colors = Theme.of(context).colorScheme;
    final enabled = widget.onSelect != null;
    return LayoutBuilder(
      builder: (context, limits) => MenuAnchor(
        controller: _menu,
        childFocusNode: _anchorFocus,
        alignmentOffset: const Offset(0, 4),
        style: MenuStyle(
          backgroundColor: WidgetStatePropertyAll(colors.surface),
          padding: const WidgetStatePropertyAll(EdgeInsets.zero),
          shape: WidgetStatePropertyAll(
            RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(10),
              side: BorderSide(color: colors.outlineVariant),
            ),
          ),
        ),
        menuChildren: [
          SizedBox(
            width: limits.maxWidth,
            child: _ChoiceList(
              options: widget.options,
              selected: widget.selected,
              multiple: widget.multiple,
              onSelect: (key) {
                if (!widget.multiple) {
                  _menu.close();
                  _anchorFocus.requestFocus();
                }
                widget.onSelect?.call(key);
              },
            ),
          ),
        ],
        builder: (context, menu, child) => InkWell(
          focusNode: _anchorFocus,
          borderRadius: BorderRadius.circular(10),
          onFocusChange: (_) => setState(() {}),
          onTap: enabled
              ? () => menu.isOpen ? menu.close() : menu.open()
              : null,
          child: InputDecorator(
            isEmpty: value == null,
            isFocused: menu.isOpen || _anchorFocus.hasFocus,
            decoration: InputDecoration(
              enabled: enabled,
              labelText: widget.label,
              errorText: widget.errorText,
              suffixIcon: Icon(
                menu.isOpen ? Icons.arrow_drop_up : Icons.arrow_drop_down,
              ),
            ),
            child: Text(
              value ?? '',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ),
      ),
    );
  }
}

class _ChoiceList extends StatefulWidget {
  const _ChoiceList({
    required this.options,
    required this.selected,
    required this.multiple,
    required this.onSelect,
  });

  final Map<String, String> options;
  final Set<String> selected;
  final bool multiple;
  final ValueChanged<String> onSelect;

  @override
  State<_ChoiceList> createState() => _ChoiceListState();
}

class _ChoiceListState extends State<_ChoiceList> {
  final _scroll = ScrollController();
  String _query = '';

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final matches = widget.options.entries
        .where((item) => item.value.toLowerCase().contains(_query))
        .toList();
    final screen = MediaQuery.of(context);
    final maximumHeight = math.min(
      280.0,
      math.max(48.0, screen.size.height - screen.viewInsets.bottom - 120),
    );
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Padding(
          padding: const EdgeInsets.all(8),
          child: TextField(
            autofocus: true,
            textInputAction: TextInputAction.search,
            decoration: const InputDecoration(
              isDense: true,
              prefixIcon: Icon(Icons.search, size: 18),
              labelText: '搜索选项',
            ),
            onChanged: (text) {
              if (_scroll.hasClients) _scroll.jumpTo(0);
              setState(() => _query = text.trim().toLowerCase());
            },
            onSubmitted: (_) {
              if (matches.length == 1) widget.onSelect(matches.single.key);
            },
          ),
        ),
        if (matches.isEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 14),
            child: Text(
              widget.options.isEmpty ? '暂无选项' : '没有匹配的选项',
              style: TextStyle(color: colors.onSurfaceVariant),
            ),
          )
        else
          SizedBox(
            height: math.min(maximumHeight, matches.length * 44.0),
            child: Scrollbar(
              controller: _scroll,
              thumbVisibility: matches.length * 44 > maximumHeight,
              child: ListView.builder(
                controller: _scroll,
                primary: false,
                padding: EdgeInsets.zero,
                itemExtent: 44,
                itemCount: matches.length,
                itemBuilder: (context, index) {
                  final item = matches[index];
                  final checked = widget.selected.contains(item.key);
                  return MenuItemButton(
                    closeOnActivate: false,
                    style: checked && !widget.multiple
                        ? ButtonStyle(
                            backgroundColor: WidgetStatePropertyAll(
                              colors.secondaryContainer,
                            ),
                          )
                        : null,
                    leadingIcon: widget.multiple
                        ? Icon(
                            checked
                                ? Icons.check_box
                                : Icons.check_box_outline_blank,
                            size: 18,
                          )
                        : null,
                    onPressed: () => widget.onSelect(item.key),
                    child: Text(
                      item.value,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  );
                },
              ),
            ),
          ),
      ],
    );
  }
}
