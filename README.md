# Sony STR-AZXX00ES AVR Integration
Home Assistant Integration using Sony's CIS-IP2 to communicate with a Sony STR-AZXX00ES AVR. (based on work by @Zimmra, and made with help from AI).

It may work with other models but I have tested with a STR-AZ1000ES. 

Place the files in the custom component directory and then add the integration. 

It requires the IP address of the AVR. 

Will allow create media player entities for each zone and an HDMI Out entity. I had a need for this so implemented it. 

I welcome collaboration as I have no need for further enhancements I'm unlikely to make changes/fixes unless it breaks for me.
Since the library @Zimmra created was no longer loading for me from PyOrg, I implemented this in a way that probably can't be made into an official integration without some help. Most of this was done with my basic knowledge of programming and lots of help from Gemini and ChatGPT. 
