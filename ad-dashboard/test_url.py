import json, urllib.parse
from pathlib import Path
DATA_FILE = Path(__file__).resolve().parent / 'data' / 'ad_detail_data.json'
d = json.load(open(DATA_FILE, encoding='utf-8'))
c = d['campaigns'][0]
cid = c['campaign_id']
st = c.get('sponsored_type', 'sp')
profile = '415169050384855'
map_json = json.dumps({'profileId': profile, 'campaignId': str(cid)}, separators=(',', ':'))
map_enc = urllib.parse.quote(map_json)
url = f'https://ads.lingxing.com/amazon/campaign-detail?advertisingIdMap={map_enc}&ggType={st}&name=advertisingList&k={cid}'
print('活动:', c['name'])
print('campaign_id:', cid)
print('类型:', st)
print()
print('生成 URL:')
print(url)
print()
print('真实 URL (用户给的):')
print('https://ads.lingxing.com/amazon/campaign-detail?advertisingIdMap=%7B%22profileId%22%3A%22415169050384855%22%2C%22campaignId%22%3A%22436479652773550%22%7D&ggType=sp&name=advertisingList&k=436479652773550')
