import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'ledger.dart';
import 'matching_rules.dart';
import 'ui.dart';

class ImportPreviewRows extends StatefulWidget {
  const ImportPreviewRows({
    super.key,
    required this.model,
    required this.previewId,
    required this.samples,
    required this.accountId,
    required this.canSaveMapping,
  });

  final LedgerModel model;
  final String previewId;
  final List<Json> samples;
  final String accountId;
  final bool canSaveMapping;

  @override
  State<ImportPreviewRows> createState() => _ImportPreviewRowsState();
}

class _ImportPreviewRowsState extends State<ImportPreviewRows> {
  final _selected = <int, String>{};
  Json? _result;
  bool _loading = false;
  bool _legacyPreview = false;
  String _error = '';

  LedgerModel get _model => widget.model;
  String get _path => '/import/preview/${widget.previewId}';
  int get _page => number(_result?['page']);

  @override
  void initState() {
    super.initState();
    _legacyPreview = !_model.supportsImportPreviewEditing;
    if (!_legacyPreview) _load(1);
  }

  Future<void> _load(int page) async {
    setState(() {
      _loading = true;
      _error = '';
    });
    try {
      final result = object(
        await _model.api.call(_path, query: {'page': '$page'}),
      );
      if (mounted) setState(() => _result = result);
    } catch (error) {
      if (mounted) {
        setState(() {
          if (error is LedgerError && error.status == 404) {
            _legacyPreview = true;
          } else {
            _error = error.toString();
          }
        });
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _edit() {
    final direction = _selected.values.toSet().single;
    final lines = _selected.keys.toList();
    return showLedgerForm(
      context,
      '批量修改 ${lines.length} 笔流水',
      submitLabel: '应用到预览',
      body: (f) => grid([
        f.select(
          'category_id',
          '匹配分类',
          _model.categoryOptions(direction: direction),
          blank: '保持当前分类',
        ),
        if (direction == 'expense')
          f.select('division', '划分', {
            ..._model.options(_model.divisions),
            unassigned: '未划分',
          }, blank: '保持当前划分'),
      ], minimum: 205),
      submit: (values) async {
        final category = string(values['category_id']);
        final division = string(values['division']);
        if (category.isEmpty && division.isEmpty)
          throw const LedgerError('请选择要修改的分类或划分');
        final result = object(
          await _model.api.call(
            '$_path/classification',
            method: 'POST',
            body: {
              'page': _page,
              'lines': lines,
              if (category.isNotEmpty) 'category_id': category,
              if (division.isNotEmpty)
                'division': division == unassigned ? null : division,
            },
          ),
        );
        if (mounted) setState(() => _result = result);
      },
    );
  }

  Future<void> _correctMapping(Json row) {
    final category = string(row['original_category']);
    final direction = string(row['direction']);
    final merchant = string(row['original_merchant']);
    final account = _model.account(widget.accountId);
    var merchantRevision = 0;
    final conditions = {
      for (final key in ['original_direction', 'original_division'])
        if (string(row[key]).isNotEmpty)
          key: '${importRuleFields[key]} · ${row[key]}',
    };
    return showLedgerForm(
      context,
      '纠正分类匹配',
      initial: {
        'category_id': row['category_id'],
        'original_direction': true,
        'account_specific': false,
        'mode': 'contains',
        'apply_all': true,
      },
      submitLabel: '保存并应用',
      body: (f) => stack([
        Note('原始分类 $category · ${directions[direction]}'),
        grid([
          f.select(
            'category_id',
            '匹配分类',
            _model.categoryOptions(direction: direction),
            required: true,
          ),
          if (direction == 'expense')
            f.select('division', '划分', {
              ..._model.options(_model.divisions),
              unassigned: '未划分',
            }, blank: '保持各自划分'),
        ], minimum: 205),
        f.check('account_specific', '仅限当前入账账户（$account）'),
        if (!flag(f.values['account_specific'])) const Muted('规则适用于所有入账账户。'),
        if (conditions.isNotEmpty)
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final item in conditions.entries)
                FilterChip(
                  label: Text(item.value, overflow: TextOverflow.ellipsis),
                  selected: flag(f.values[item.key]),
                  onSelected: (selected) => f.set(item.key, selected),
                ),
            ],
          ),
        grid([
          f.text(
            'pattern',
            '商户条件（可选）',
            max: 250,
            hint: '留空则不限制商户',
            revision: merchantRevision,
          ),
          f.select('mode', '商户匹配方式', {
            'contains': '包含',
            'regex': '正则',
          }, required: true),
        ], minimum: 205),
        if (merchant.isNotEmpty)
          Align(
            alignment: Alignment.centerLeft,
            child: ActionChip(
              label: const Text('填入原始商户'),
              tooltip: merchant,
              onPressed: () {
                merchantRevision++;
                f.set(
                  'pattern',
                  f.value('mode') == 'regex'
                      ? RegExp.escape(merchant)
                      : merchant,
                );
              },
            ),
          ),
        f.check('apply_all', '同时更新本次符合条件的流水'),
      ]),
      submit: (values) async {
        final division = string(values['division']);
        final result = object(
          await _model.api.call(
            '$_path/mapping',
            method: 'POST',
            body: {
              'line': number(row['source_line']),
              'page': _page,
              'category_id': values['category_id'],
              'account_specific': flag(values['account_specific']),
              'pattern': string(values['pattern']).trim(),
              'mode': values['mode'],
              if (division.isNotEmpty)
                'division': division == unassigned ? null : division,
              'match_fields': [
                for (final key in conditions.keys)
                  if (flag(values[key])) key,
              ],
              'apply_all': flag(values['apply_all']),
            },
          ),
        );
        _model.updateMatchingRules(records(result['rules']));
        if (!mounted) return;
        setState(() => _result = object(result['preview']));
        message(context, '规则已保存，已应用到 ${result['updated']} 笔预览流水。');
      },
    );
  }

  void _select(Json row, bool selected) {
    final line = number(row['source_line']);
    if (selected) {
      _selected[line] = string(row['direction']);
    } else {
      _selected.remove(line);
    }
  }

  @override
  Widget build(BuildContext context) {
    final items = _legacyPreview ? widget.samples : records(_result?['items']);
    final editable = items
        .where((item) => item['result'] != 'duplicate')
        .map((item) => object(item['record']))
        .toList();
    final allChecked =
        editable.isNotEmpty &&
        editable.every((row) => _selected.containsKey(row['source_line']));
    final mixedDirections = _selected.values.toSet().length > 1;
    final pages = number(_result?['pages']);
    return stack([
      if (_legacyPreview) const Note('当前使用基础预览。重启知余服务后可查看完整流水并批量编辑。'),
      if (!_legacyPreview && widget.canSaveMapping && items.isNotEmpty)
        const Muted('点击原始分类可纠正匹配并保存规则。'),
      if (!_legacyPreview && !widget.canSaveMapping && items.isNotEmpty)
        const Muted('重启知余服务后可从原始分类保存匹配规则。'),
      if (items.isNotEmpty && !_legacyPreview)
        Wrap(
          spacing: 12,
          runSpacing: 5,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Checkbox(
                  value: allChecked,
                  onChanged: _loading || editable.isEmpty
                      ? null
                      : (checked) => setState(() {
                          for (final row in editable) {
                            _select(row, checked == true);
                          }
                        }),
                ),
                const Text('本页全选'),
              ],
            ),
            button(
              '批量修改',
              _loading || _selected.isEmpty || mixedDirections ? null : _edit,
              icon: Icons.edit_outlined,
            ),
            Muted('已选 ${_selected.length} 笔'),
            if (_selected.isNotEmpty)
              TextButton(
                onPressed: () => setState(_selected.clear),
                child: const Text('取消选中'),
              ),
            if (mixedDirections) const Muted('请分开选择收入与支出流水。'),
          ],
        ),
      if (items.isNotEmpty)
        ledgerTable(
          [
            if (!_legacyPreview) '选择',
            '行号',
            '时间',
            '商户',
            '金额',
            '原始分类',
            '匹配分类',
            '划分',
            '收支类型',
            '预览',
          ],
          [for (final item in items) _cells(item, object(item['record']))],
          rowTint: (index) => divisionTint(
            context,
            _model,
            object(items[index]['record'])['division'],
          ),
        )
      else if (_result != null || _legacyPreview)
        const EmptyState('当前范围内没有可预览的流水。'),
      if (_loading) const LinearProgressIndicator(),
      if (_error.isNotEmpty)
        Row(
          children: [
            Expanded(child: Note(_error, warning: true)),
            TextButton(
              onPressed: () => _load(_page == 0 ? 1 : _page),
              child: const Text('重试'),
            ),
          ],
        ),
      if (pages > 1 && !_legacyPreview)
        Wrap(
          spacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            button(
              '上一页',
              _page <= 1 || _loading ? null : () => _load(_page - 1),
            ),
            Muted('$_page / $pages 页 · ${_result?['total']} 笔'),
            button(
              '下一页',
              _page >= pages || _loading ? null : () => _load(_page + 1),
            ),
          ],
        ),
    ]);
  }

  List<Widget> _cells(Json item, Json row) {
    const outcomes = {'new': '新增', 'duplicate': '跳过', 'pending': '待确认'};
    final line = number(row['source_line']);
    final direction = directions[row['direction']] ?? '—';
    final originalDirection = string(row['original_direction']);
    final effectiveType = row['status'] == 'excluded' ? '不计收支' : direction;
    final originalCategory = string(row['original_category']);
    final editableCategory =
        widget.canSaveMapping &&
        !_legacyPreview &&
        item['result'] != 'duplicate' &&
        originalCategory.isNotEmpty;
    return [
      if (!_legacyPreview)
        Checkbox(
          value: _selected.containsKey(line),
          onChanged: item['result'] == 'duplicate' || _loading
              ? null
              : (checked) => setState(() => _select(row, checked == true)),
        ),
      Text('$line'),
      Text(localAt(row['occurred_at']).substring(0, 10)),
      _cell(transactionLabel(row), width: 125),
      Amount(money(row['amount']), size: 13),
      if (editableCategory)
        SizedBox(
          width: 113,
          child: TextButton(
            style: TextButton.styleFrom(padding: EdgeInsets.zero),
            onPressed: _loading ? null : () => _correctMapping(row),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Flexible(
                  child: Text(
                    originalCategory,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(width: 4),
                const Icon(Icons.edit_outlined, size: 15),
              ],
            ),
          ),
        )
      else
        _cell(originalCategory, width: 113),
      _cell(_model.categoryLabel(row['category_id']), width: 115),
      DivisionLabel(_model, row['division']),
      Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TransactionDirection(
            row['direction'],
            excluded: row['status'] == 'excluded',
          ),
          if (originalDirection.isNotEmpty &&
              originalDirection != effectiveType)
            _cell('原始 $originalDirection', width: 92),
        ],
      ),
      Text(outcomes[item['result']] ?? ''),
    ];
  }

  Widget _cell(String value, {required double width}) => SizedBox(
    width: width,
    child: Tooltip(
      message: value,
      child: Text(
        value.isEmpty ? '—' : value,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
    ),
  );
}
