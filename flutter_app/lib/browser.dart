// Browser I/O is isolated here so the ledger widgets use ordinary Dart data.
// ignore_for_file: deprecated_member_use, avoid_web_libraries_in_flutter

import 'dart:async';
import 'dart:convert';
import 'dart:html' as html;
import 'dart:typed_data';

import 'package:flutter/services.dart';

typedef Json = Map<String, dynamic>;

String string(Object? value) => value?.toString() ?? '';
int number(Object? value) =>
    value is num ? value.toInt() : int.tryParse(string(value)) ?? 0;
bool flag(Object? value) => value == true || value == 1;
Json object(Object? value) => value is Json ? value : <String, dynamic>{};
List<dynamic> array(Object? value) => value is List ? value : const [];
List<Json> records(Object? value) => array(value).whereType<Json>().toList();

class LedgerError implements Exception {
  const LedgerError(this.message, [this.status = 0]);

  final String message;
  final int status;

  @override
  String toString() => message;
}

Future<ByteBuffer?> loadFont(String name) async {
  final response = await _request('/ui/fonts/$name', binary: true);
  return response.status == 200 ? response.response as ByteBuffer? : null;
}

typedef FontSource = ({String file, String family});

Future<void> loadLocalFonts() async {
  const fonts = <FontSource>[
    (file: 'RemiSans.ttf', family: 'Remi Sans'),
    (file: 'RemiEmoji.ttf', family: 'Remi Emoji'),
  ];
  await Future.wait(
    fonts.map((font) async {
      try {
        final bytes = await loadFont(font.file);
        if (bytes == null) return;
        final data = ByteData.view(bytes);
        await (FontLoader(font.family)..addFont(Future.value(data))).load();
      } catch (_) {
        // Keep the app usable if an optional font cannot be loaded.
      }
    }),
  );
}

Future<html.HttpRequest> _request(
  String url, {
  String method = 'GET',
  Object? body,
  Map<String, String> headers = const {},
  bool binary = false,
}) async {
  final request = html.HttpRequest()
    ..open(method, url)
    ..responseType = binary ? 'arraybuffer' : 'text'
    ..timeout = 120000;
  headers.forEach(request.setRequestHeader);
  final completed = Completer<html.HttpRequest>();
  final subscriptions = <StreamSubscription>[
    request.onLoad.listen((_) => completed.complete(request)),
    request.onError.listen(
      (_) => completed.completeError(const LedgerError('无法连接知余服务')),
    ),
    request.onTimeout.listen(
      (_) => completed.completeError(const LedgerError('请求超时，请重试')),
    ),
    request.onAbort.listen(
      (_) => completed.completeError(const LedgerError('请求已取消')),
    ),
  ];
  try {
    request.send(body);
    return await completed.future;
  } finally {
    for (final subscription in subscriptions) {
      await subscription.cancel();
    }
  }
}

class BrowserApi {
  String token = '';
  int generation = 0;
  void Function()? onActivity;
  void Function(String)? onLocked;

  BrowserApi() {
    _pageHide = html.window.onPageHide.listen((_) {
      if (token.isNotEmpty) {
        html.window.navigator.sendBeacon('/api/logout', token);
        onLocked?.call('请重新解锁账本');
      }
    });
  }

  late final StreamSubscription<html.Event> _pageHide;

  void dispose() => unawaited(_pageHide.cancel());

  void clear() {
    token = '';
    generation++;
  }

  Future<dynamic> call(
    String path, {
    String method = 'GET',
    Object? body,
    Map<String, String>? query,
    String? download,
  }) async {
    final requestedGeneration = generation;
    final url = Uri(path: '/api$path', queryParameters: query).toString();
    final upload = body is html.FormData;
    final response = await _request(
      url,
      method: method,
      headers: {
        if (token.isNotEmpty) 'X-Remi-Session': token,
        if (body != null && !upload) 'Content-Type': 'application/json',
      },
      body: body == null || upload ? body : jsonEncode(body),
      binary: download != null,
    );
    if (requestedGeneration != generation) throw const LedgerError('账本会话已结束');
    final status = response.status ?? 0;
    if (status < 200 || status >= 300) {
      var error = '请求失败（$status）';
      try {
        final raw = download == null
            ? response.responseText!
            : utf8.decode((response.response as ByteBuffer).asUint8List());
        final message = object(jsonDecode(raw))['error'];
        if (message is String) error = message;
      } catch (_) {}
      if (status == 401 && token.isNotEmpty) onLocked?.call(error);
      throw LedgerError(error, status);
    }
    if (token.isNotEmpty) onActivity?.call();
    if (download != null) {
      final contents = (response.response as ByteBuffer).asUint8List();
      final blob = html.Blob([
        contents,
      ], response.getResponseHeader('Content-Type') ?? '');
      final url = html.Url.createObjectUrlFromBlob(blob);
      final link = html.AnchorElement(href: url)..download = download;
      html.document.body?.append(link);
      link.click();
      link.remove();
      Timer(const Duration(seconds: 4), () => html.Url.revokeObjectUrl(url));
      return null;
    }
    return status == 204 ? null : jsonDecode(response.responseText!);
  }
}

class StatementFile {
  const StatementFile(this.file);

  final html.File file;
  String get name => file.name;

  static Future<StatementFile?> pick() async {
    final input = html.FileUploadInputElement()..accept = '.csv,.tsv,.xlsx';
    final picked = Completer<StatementFile?>();
    final change = input.onChange.listen((_) {
      final files = input.files;
      if (!picked.isCompleted) {
        picked.complete(
          files == null || files.isEmpty ? null : StatementFile(files.first),
        );
      }
    });
    final cancel = input.on['cancel'].listen((_) {
      if (!picked.isCompleted) picked.complete(null);
    });
    try {
      input.click();
      return await picked.future;
    } finally {
      await change.cancel();
      await cancel.cancel();
    }
  }

  Object upload(Json settings) => html.FormData()
    ..appendBlob('file', file, name)
    ..append('settings', jsonEncode(settings));
}

String? readTheme() {
  try {
    return html.window.localStorage['remi-theme'] ??
        html.window.localStorage['notemoney-theme'];
  } catch (_) {
    return null;
  }
}

void writeTheme(String value) {
  try {
    html.window.localStorage['remi-theme'] = value;
  } catch (_) {
    // The selected theme still applies for the current page.
  }
}
