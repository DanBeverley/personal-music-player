import 'dart:convert';

import 'package:http/http.dart' as http;

import 'auth_provider.dart';
import 'proxy_runtime.dart';

Future<http.Response> postRecommendation(
  Map<String, dynamic> body, {
  Duration timeout = recommendRequestTimeout,
}) {
  return runRecommendationRequest(
    proxyControlHttpClient.post(
      buildProxyUri('/recommend'),
      headers: {
        'Content-Type': 'application/json',
        ...proxyAccountHeaders(body['user_scope_id'] as String?),
      },
      body: jsonEncode(body),
    ),
    timeout,
  );
}
