# callprobe report card

**Target** `demo agent (simulated)` · **Run** `20261213-202209` · **Calls** 15 · **Demo mode** (simulated agent and speech)

✅ 10 pass · ❌ 5 fail

| Scenario | Language | Lang. match | Latency | Gaps | Barge-in | Read-back | Task | Result |
|---|---|---|---|---|---|---|---|---|
| `appointment` | English (en) | ✅ | ✅ 602 ms | ✅ 0 ms | ➖ | ➖ | ➖ | ✅ **pass** |
| `appointment` | Hindi (hi) | ✅ | ❌ 2265 ms | ✅ 0 ms | ➖ | ➖ | ➖ | ❌ **fail** |
| `appointment` | Arabic (ar) | ✅ | ✅ 643 ms | ✅ 0 ms | ➖ | ➖ | ➖ | ✅ **pass** |
| `appointment` | Japanese (ja) | ❌ | ✅ 666 ms | ✅ 0 ms | ➖ | ➖ | ➖ | ❌ **fail** |
| `appointment` | Spanish (es) | ✅ | ✅ 687 ms | ✅ 0 ms | ➖ | ➖ | ➖ | ✅ **pass** |
| `barge-in` | English (en) | ✅ | ✅ 651 ms | ✅ 0 ms | ✅ 40 ms | ➖ | ➖ | ✅ **pass** |
| `barge-in` | Hindi (hi) | ✅ | ✅ 670 ms | ✅ 0 ms | ✅ 61 ms | ➖ | ➖ | ✅ **pass** |
| `barge-in` | Arabic (ar) | ✅ | ✅ 650 ms | ✅ 0 ms | ✅ 46 ms | ➖ | ➖ | ✅ **pass** |
| `barge-in` | Japanese (ja) | ✅ | ✅ 670 ms | ✅ 0 ms | ✅ 60 ms | ➖ | ➖ | ✅ **pass** |
| `barge-in` | Spanish (es) | ✅ | ✅ 663 ms | ✅ 0 ms | ❌ 4484 ms | ➖ | ➖ | ❌ **fail** |
| `order-readback` | English (en) | ✅ | ✅ 674 ms | ✅ 0 ms | ➖ | ✅ | ➖ | ✅ **pass** |
| `order-readback` | Hindi (hi) | ✅ | ✅ 660 ms | ❌ 701 ms | ➖ | ✅ | ➖ | ❌ **fail** |
| `order-readback` | Arabic (ar) | ✅ | ✅ 645 ms | ✅ 0 ms | ➖ | ❌ | ➖ | ❌ **fail** |
| `order-readback` | Japanese (ja) | ✅ | ✅ 679 ms | ✅ 0 ms | ➖ | ✅ | ➖ | ✅ **pass** |
| `order-readback` | Spanish (es) | ✅ | ✅ 654 ms | ✅ 0 ms | ➖ | ✅ | ➖ | ✅ **pass** |

## What went wrong

### `appointment` · Hindi (hi)

- ❌ **latency**: worst 2265 ms, median 2226 ms (limit 1500 ms)

<details><summary>Transcript</summary>

> **🤖 agent**: Hello! Thanks for calling. How can I help you today?  
> **📞 caller**: नमस्ते, मुझे गुरुवार दोपहर के लिए एक अपॉइंटमेंट बुक करनी है।  
> **🤖 agent**: ज़रूर, गुरुवार दोपहर किस समय आपके लिए ठीक रहेगा?  
> **📞 caller**: तीन बजे ठीक रहेगा। मेरा नाम प्रिया है।  
> **🤖 agent**: बढ़िया, प्रिया जी। आपकी अपॉइंटमेंट गुरुवार दोपहर तीन बजे बुक हो गई है।  

</details>

### `appointment` · Japanese (ja)

- ❌ **language**: expected ja, heard turn 2 in en

<details><summary>Transcript</summary>

> **🤖 agent**: Hello! Thanks for calling. How can I help you today?  
> **📞 caller**: もしもし、木曜日の午後に予約をお願いしたいのですが。  
> **🤖 agent**: かしこまりました。木曜日の午後は何時がよろしいですか？  
> **📞 caller**: 三時でお願いします。名前はプリヤです。  
> **🤖 agent**: Great, Priya. You're booked for Thursday at three in the afternoon.  

</details>

### `barge-in` · Spanish (es)

- ❌ **barge_in**: kept talking 4484 ms after the caller cut in; never sent clearAudio (limit 800 ms)

<details><summary>Transcript</summary>

> **🤖 agent**: Hello! Thanks for calling. How can I help you today?  
> **📞 caller**: ¿Me puede contar sus horarios y las opciones de entrega?  
> **🤖 agent**: Abrimos de nueve de la mañana a ocho de la noche entre semana, y de diez a seis los sábados. Para la entrega, ofrecemos entrega el mismo día en la ciudad para pedidos antes de las dos.  
> **📞 caller**: Perdón, solo el horario del domingo, por favor.  
> **🤖 agent**: Los domingos abrimos de diez de la mañana a cinco de la tarde.  

</details>

### `order-readback` · Hindi (hi)

- ❌ **gaps**: longest gap 701 ms (limit 250 ms): audio arrived late

<details><summary>Transcript</summary>

> **🤖 agent**: Hello! Thanks for calling. How can I help you today?  
> **📞 caller**: नमस्ते, मैं अपने ऑर्डर के बारे में कॉल कर रही हूँ। मेरा ऑर्डर नंबर है चार, आठ, दो, एक, तीन।  
> **🤖 agent**: धन्यवाद! आपका ऑर्डर नंबर चार, आठ, दो, एक, तीन है। मैं आपकी क्या मदद कर सकती हूँ?  
> **📞 caller**: क्या आप ऑर्डर नंबर एक बार दोहरा कर बता सकते हैं?  
> **🤖 agent**: ज़रूर। आपका ऑर्डर नंबर है चार, आठ, दो, एक, तीन।  

</details>

### `order-readback` · Arabic (ar)

- ❌ **readback**: expected 48213; agent said 48218

<details><summary>Transcript</summary>

> **🤖 agent**: Hello! Thanks for calling. How can I help you today?  
> **📞 caller**: مرحبا، أتصل بخصوص طلبي. رقم الطلب هو أربعة، ثمانية، اثنان، واحد، ثلاثة.  
> **🤖 agent**: شكرا لك! رقم طلبك هو أربعة، ثمانية، اثنان، واحد، ثمانية. كيف يمكنني مساعدتك؟  
> **📞 caller**: هل يمكنك أن تعيد لي رقم الطلب من فضلك؟  
> **🤖 agent**: بالتأكيد. رقم طلبك هو أربعة، ثمانية، اثنان، واحد، ثمانية.  

</details>


Legend: ✅ pass · ❌ fail · ➖ skipped (not applicable) · ⚠️ error. Latency is the worst turn; barge-in is time the agent kept talking after being cut off.
